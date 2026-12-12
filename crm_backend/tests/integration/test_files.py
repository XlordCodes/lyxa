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
    assert download.headers["content-type"].startswith("application/pdf")
    assert download.headers["content-disposition"].startswith("attachment;")
    assert download.headers["x-content-type-options"] == "nosniff"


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
