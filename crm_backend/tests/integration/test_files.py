# tests/integration/test_files.py
"""
Attached documents: the type comes from the bytes, the file is served as an
attachment, and one workspace cannot reach another's file.

Northstar carries a document its workspace's accounting tool issued. That makes
the file the one input a customer supplies which is later served back to a
person, so the rules here are the difference between a stored document and a
stored problem.
"""

import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<<>>\n%%EOF\n"
HTML = b"<html><script>alert(1)</script></html>"


async def test_a_pdf_is_stored_and_served_as_an_attachment(client: AsyncClient, auth_headers):
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("invoice-2026-07.pdf", PDF, "application/pdf")},
        headers=auth_headers,
    )
    assert upload.status_code == 201, upload.text
    assert upload.json()["mime_type"] == "application/pdf"

    download = await client.get(f"/v1/api/files/{upload.json()['id']}", headers=auth_headers)
    assert download.status_code == 200
    assert download.content == PDF
    assert download.headers["content-type"] == "application/octet-stream"
    assert download.headers["content-disposition"].startswith("attachment;")
    assert download.headers["x-content-type-options"] == "nosniff"
    assert download.headers["content-security-policy"] == "sandbox"


async def test_a_download_cannot_be_rendered_by_the_browser(
    client: AsyncClient, auth_headers
):
    """
    The three headers that stop a stored document becoming a script on this
    app's origin, each checked on its own so removing one fails a test.
    """
    upload = await client.post(
        "/v1/api/files",
        files={"file": (f"render-{uuid.uuid4().hex[:6]}.pdf", PDF, "application/pdf")},
        headers=auth_headers,
    )
    assert upload.status_code == 201, upload.text

    download = await client.get(f"/v1/api/files/{upload.json()['id']}", headers=auth_headers)

    assert download.status_code == 200
    assert download.headers["content-type"] == "application/octet-stream"
    assert download.headers["x-content-type-options"] == "nosniff"
    assert download.headers["content-security-policy"] == "sandbox"
    assert download.headers["content-disposition"].startswith("attachment;")


async def test_a_script_or_a_page_is_refused_by_name(client: AsyncClient, auth_headers):
    """
    An HTML or SVG document runs its own script when a browser renders it, which
    is why the store refuses the kind of file rather than trusting the bytes
    alone to be harmless.
    """
    for name, content in (
        ("invoice.html", PDF),
        ("invoice.svg", PDF),
        ("invoice.js", PDF),
        ("invoice.exe", PDF),
    ):
        refused = await client.post(
            "/v1/api/files",
            files={"file": (name, content, "application/octet-stream")},
            headers=auth_headers,
        )
        assert refused.status_code == 400, name
        assert "not kept here" in refused.json()["detail"], name


async def test_a_name_that_disagrees_with_the_bytes_is_refused(
    client: AsyncClient, auth_headers
):
    """A PDF called .png is refused rather than relabelled as a PNG."""
    refused = await client.post(
        "/v1/api/files",
        files={"file": ("scan.png", PDF, "image/png")},
        headers=auth_headers,
    )
    assert refused.status_code == 400
    assert "the bytes are application/pdf" in refused.json()["detail"]


async def test_the_size_cap_is_enforced(client: AsyncClient, auth_headers, monkeypatch):
    from app.services import file_store

    monkeypatch.setattr(file_store, "max_bytes", lambda: 16)
    too_big = await client.post(
        "/v1/api/files",
        files={"file": ("big.pdf", PDF, "application/pdf")},
        headers=auth_headers,
    )
    assert too_big.status_code == 400
    assert "larger than" in too_big.json()["detail"]


async def test_a_quote_in_the_name_cannot_break_the_header(
    client: AsyncClient, auth_headers
):
    upload = await client.post(
        "/v1/api/files",
        files={"file": ('we"ird name.pdf', PDF, "application/pdf")},
        headers=auth_headers,
    )
    assert upload.status_code == 201, upload.text
    download = await client.get(f"/v1/api/files/{upload.json()['id']}", headers=auth_headers)
    disposition = download.headers["content-disposition"]
    # The name reaches the header quoted once and encoded once: a client cannot
    # close the quote early and append a header of its own.
    assert disposition.count('"') == 2
    assert "filename*=UTF-8''" in disposition
    assert "name.pdf" in disposition


async def test_a_file_that_is_not_one_of_the_three_types_is_refused(
    client: AsyncClient, auth_headers
):
    """
    A name is not a type. An HTML file called .pdf would be served back into a
    browser, which is exactly what the sniffing is for.
    """
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("invoice.pdf", HTML, "application/pdf")},
        headers=auth_headers,
    )
    assert upload.status_code == 400
    assert "not a PDF, PNG or JPEG" in upload.json()["detail"]


async def test_a_name_with_a_path_in_it_cannot_choose_where_the_file_goes(
    client: AsyncClient, auth_headers
):
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("../../etc/passwd.pdf", PDF, "application/pdf")},
        headers=auth_headers,
    )
    assert upload.status_code == 201, upload.text
    assert upload.json()["filename"] == "passwd.pdf"


async def test_another_workspace_cannot_read_the_file(
    client: AsyncClient, auth_headers, make_workspace_user, headers_for
):
    upload = await client.post(
        "/v1/api/files",
        files={"file": (f"private-{uuid.uuid4().hex[:6]}.pdf", PDF, "application/pdf")},
        headers=auth_headers,
    )
    assert upload.status_code == 201

    stranger = headers_for(make_workspace_user(name="File Stranger"))
    res = await client.get(f"/v1/api/files/{upload.json()['id']}", headers=stranger)

    assert res.status_code == 404
    assert res.content != PDF


async def test_an_empty_file_is_refused(client: AsyncClient, auth_headers):
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("empty.pdf", b"", "application/pdf")},
        headers=auth_headers,
    )
    assert upload.status_code == 400
    assert "empty" in upload.json()["detail"].lower()


async def test_an_invoice_carries_the_document_that_was_issued_elsewhere(
    client: AsyncClient, auth_headers, db_session, test_user
):
    """
    The accounting tool issues the invoice; this product carries it.

    So the record holds what the document says - issuer, number, date - and the
    file, and it has no number of its own.
    """
    from decimal import Decimal

    from app.models.crm import Contact
    from app.models.finance import Invoice

    contact = Contact(
        tenant_id=test_user.tenant_id,
        name="Documented Customer",
        email=f"doc_{uuid.uuid4().hex[:8]}@example.com",
        owner_id=test_user.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    invoice = Invoice(
        tenant_id=test_user.tenant_id,
        contact_id=contact.id,
        total_amount=Decimal("1180.00"),
        status="draft",
    )
    db_session.add(invoice)
    db_session.commit()
    db_session.refresh(invoice)

    upload = await client.post(
        "/v1/api/files",
        files={"file": ("gst-issued-by-tally.pdf", PDF, "application/pdf")},
        headers=auth_headers,
    )
    assert upload.status_code == 201, upload.text

    res = await client.put(
        f"/v1/api/finance/invoices/{invoice.id}/document",
        json={
            "file_id": upload.json()["id"],
            "issuer": "Tally Solutions",
            "number": "TAL/2026-27/0042",
            "document_date": "2026-12-01",
        },
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["document_issuer"] == "Tally Solutions"
    assert body["document_number"] == "TAL/2026-27/0042"
    assert body["document_date"] == "2026-12-01"
    assert body["document_file_id"] == upload.json()["id"]
    # No number of ours: the only number on the record is the one the document
    # carries. The field exists on every invoice now, because an invoice can
    # also be one Northstar issued, so the assertion is that it is empty rather
    # than that the key is absent.
    assert body.get("invoice_number") is None
    assert body.get("issued_at") is None


async def test_a_document_from_another_workspace_cannot_be_attached(
    client: AsyncClient, auth_headers, db_session, test_user, make_workspace_user, headers_for
):
    from decimal import Decimal

    from app.models.crm import Contact
    from app.models.finance import Invoice

    stranger = make_workspace_user(name="Document Stranger")
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("theirs.pdf", PDF, "application/pdf")},
        headers=headers_for(stranger),
    )
    assert upload.status_code == 201

    contact = Contact(
        tenant_id=test_user.tenant_id,
        name="My Customer",
        email=f"mine_{uuid.uuid4().hex[:8]}@example.com",
        owner_id=test_user.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    invoice = Invoice(
        tenant_id=test_user.tenant_id,
        contact_id=contact.id,
        total_amount=Decimal("100.00"),
        status="draft",
    )
    db_session.add(invoice)
    db_session.commit()
    db_session.refresh(invoice)

    res = await client.put(
        f"/v1/api/finance/invoices/{invoice.id}/document",
        json={
            "file_id": upload.json()["id"],
            "issuer": "Somebody Else",
            "number": "X-1",
            "document_date": "2026-12-01",
        },
        headers=auth_headers,
    )

    assert res.status_code == 404
    assert "not in this workspace" in res.json()["detail"]


def _jpeg_with_a_payload() -> bytes:
    """A real JPEG whose EXIF comment carries a script tag."""
    from io import BytesIO

    from PIL import Image

    image = Image.new("RGB", (24, 24), (10, 20, 30))
    exif = image.getexif()
    exif[0x9286] = "<script>alert(1)</script>"  # UserComment
    out = BytesIO()
    image.save(out, format="JPEG", exif=exif)
    return out.getvalue()


def _png_with_a_payload() -> bytes:
    """A real PNG with a text chunk, and bytes appended after the image data."""
    from io import BytesIO

    from PIL import Image

    image = Image.new("RGB", (16, 16), (200, 30, 30))
    out = BytesIO()
    image.save(out, format="PNG", pnginfo=None)
    return out.getvalue() + b"<html><script>alert(1)</script></html>"


async def test_an_images_metadata_is_dropped_before_it_is_stored(client: AsyncClient, auth_headers):
    """
    The store keeps the picture, not the file: a payload in an EXIF comment is
    not served back to whoever opens the document later.
    """
    original = _jpeg_with_a_payload()
    assert b"<script>" in original

    upload = await client.post(
        "/v1/api/files",
        files={"file": ("photo.jpg", original, "image/jpeg")},
        headers=auth_headers,
    )
    assert upload.status_code == 201, upload.text

    download = await client.get(f"/v1/api/files/{upload.json()['id']}", headers=auth_headers)
    assert download.status_code == 200
    assert download.content.startswith(b"\xff\xd8\xff")
    assert b"<script>" not in download.content
    assert download.content != original


async def test_bytes_appended_after_an_image_are_dropped(client: AsyncClient, auth_headers):
    """
    A polyglot file - an image a browser also reads as a page - becomes an
    image. The appended part is gone, so the file cannot be both.
    """
    original = _png_with_a_payload()
    assert b"<script>" in original

    upload = await client.post(
        "/v1/api/files",
        files={"file": ("logo.png", original, "image/png")},
        headers=auth_headers,
    )
    assert upload.status_code == 201, upload.text

    download = await client.get(f"/v1/api/files/{upload.json()['id']}", headers=auth_headers)
    assert download.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert b"<script>" not in download.content


async def test_a_file_that_only_looks_like_an_image_is_refused(client: AsyncClient, auth_headers):
    """The signature is not the image: a PNG header on rubbish is refused."""
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("broken.png", b"\x89PNG\r\n\x1a\n" + b"not really a png" * 10, "image/png")},
        headers=auth_headers,
    )
    assert upload.status_code == 400, upload.text
    assert "could not be read" in upload.text


async def test_a_pdf_is_not_re_encoded(client: AsyncClient, auth_headers):
    """Only images are decoded; a PDF is stored byte for byte as it arrived."""
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("invoice.pdf", PDF, "application/pdf")},
        headers=auth_headers,
    )
    assert upload.status_code == 201, upload.text
    download = await client.get(f"/v1/api/files/{upload.json()['id']}", headers=auth_headers)
    assert download.content == PDF
