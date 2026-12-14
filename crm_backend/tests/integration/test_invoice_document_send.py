# tests/integration/test_invoice_document_send.py
"""
The invoice the accounting tool issued, sent to the customer over WhatsApp.

The document is the one file a workspace uploads that then leaves again, and it
is the customer's own tax invoice. So the tests here check three things at once:
it goes by an uploaded id rather than a public link, it is the display name the
customer sees and not the name on our disk, and the send passes the same consent
and window rules as any other free-form message.

Meta is not reachable from a test: the two client calls are replaced and
everything on this side of them runs for real.
"""

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from app.integrations.whatsapp_client import whatsapp_client

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<<>>\n%%EOF\n"
PHONE = "+919444285541"


@pytest.fixture
def tenant_with_credentials(test_workspace, db_session):
    tenant, _roles = test_workspace
    tenant.wa_phone_number_id = "1234567890"
    tenant.wa_access_token = "test-token"
    db_session.add(tenant)
    db_session.commit()
    return tenant


@pytest.fixture
def customer(tenant_with_credentials, db_session):
    """A customer with a phone, consent for service messages, and an open window."""

    from app.models.auth import User
    from app.models.crm import Contact
    from app.services.chat_service import ChatService
    from app.services.consent_service import ConsentService

    owner = db_session.query(User).filter(User.tenant_id == tenant_with_credentials.id).first()
    contact = Contact(
        tenant_id=tenant_with_credentials.id,
        name="Invoiced Customer",
        phone=PHONE,
        email=f"inv_{uuid.uuid4().hex[:8]}@example.com",
        owner_id=owner.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    ConsentService(db_session).record(
        tenant_with_credentials.id, contact.id, "whatsapp", "service", "granted",
        basis="implied_transaction",
    )
    ChatService(db_session).save_incoming(
        tenant_with_credentials.id, PHONE, "Please send the invoice when it is ready."
    )
    return contact


async def _invoice_with_document(client, db_session, auth_headers, tenant_id, contact_id):
    from app.models.finance import Invoice

    invoice = Invoice(
        tenant_id=tenant_id,
        contact_id=contact_id,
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

    attach = await client.put(
        f"/v1/api/finance/invoices/{invoice.id}/document",
        json={
            "file_id": upload.json()["id"],
            "issuer": "Tally Solutions",
            "number": "TAL/2026-27/0042",
            "document_date": "2026-12-01",
        },
        headers=auth_headers,
    )
    assert attach.status_code == 200, attach.text
    return invoice


@pytest.fixture
def provider(monkeypatch):
    """The two provider calls, recorded instead of made."""

    upload = AsyncMock(return_value="media-abc123")
    send = AsyncMock(return_value={"messages": [{"id": "wamid.DOC1"}]})
    monkeypatch.setattr(whatsapp_client, "upload_media", upload)
    monkeypatch.setattr(whatsapp_client, "send_document_message", send)
    return upload, send


async def test_the_document_goes_by_uploaded_id_and_keeps_its_name(
    client, auth_headers, db_session, tenant_with_credentials, customer, provider
):
    upload, send = provider
    invoice = await _invoice_with_document(
        client, db_session, auth_headers, tenant_with_credentials.id, customer.id
    )

    res = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/send-document",
        json={},
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "sent"
    assert body["provider_message_id"] == "wamid.DOC1"
    # No number given, so it went to the invoice's own customer.
    assert body["to_number"] == PHONE
    assert body["filename"] == "gst-issued-by-tally.pdf"

    assert upload.await_count == 1
    uploaded = upload.await_args.kwargs
    assert uploaded["content"] == PDF, "the stored bytes, not a re-encoded copy"
    assert uploaded["mime_type"] == "application/pdf"
    assert uploaded["filename"] == "gst-issued-by-tally.pdf"

    assert send.await_count == 1
    sent = send.await_args.kwargs
    assert sent["media_id"] == "media-abc123"
    assert sent["to_phone"] == PHONE
    assert sent["filename"] == "gst-issued-by-tally.pdf"
    assert "link" not in sent, "a link would hand the customer's invoice to anyone who found it"


async def test_the_conversation_shows_the_document_that_was_sent(
    client, auth_headers, db_session, tenant_with_credentials, customer, provider
):
    from app.models.chat import ChatMessage

    invoice = await _invoice_with_document(
        client, db_session, auth_headers, tenant_with_credentials.id, customer.id
    )

    res = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/send-document",
        json={"caption": "Here is your invoice for December."},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text

    stored = (
        db_session.query(ChatMessage)
        .filter(
            ChatMessage.tenant_id == tenant_with_credentials.id,
            ChatMessage.message_id == "wamid.DOC1",
        )
        .one()
    )
    assert stored.message_type == "outgoing_document"
    assert stored.text == "Here is your invoice for December."


async def test_an_invoice_with_no_document_is_refused(
    client, auth_headers, db_session, tenant_with_credentials, customer, provider
):
    from app.models.finance import Invoice

    upload, send = provider
    invoice = Invoice(
        tenant_id=tenant_with_credentials.id,
        contact_id=customer.id,
        total_amount=Decimal("500.00"),
        status="draft",
    )
    db_session.add(invoice)
    db_session.commit()
    db_session.refresh(invoice)

    res = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/send-document",
        json={},
        headers=auth_headers,
    )

    assert res.status_code == 409, res.text
    assert "nothing to send" in res.json()["detail"].lower()
    assert upload.await_count == 0 and send.await_count == 0


async def test_a_customer_who_withdrew_consent_is_not_sent_the_invoice(
    client, auth_headers, db_session, tenant_with_credentials, customer, provider
):
    """
    An invoice being owed does not make the message allowed.

    Consent is recorded per channel and purpose, and a service message still
    needs it. The refusal happens before the file is uploaded, so nothing leaves
    the workspace either.
    """
    from app.services.consent_service import ConsentService

    upload, send = provider
    invoice = await _invoice_with_document(
        client, db_session, auth_headers, tenant_with_credentials.id, customer.id
    )
    ConsentService(db_session).record(
        tenant_with_credentials.id, customer.id, "whatsapp", "service", "revoked",
        basis="customer said stop",
    )

    res = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/send-document",
        json={},
        headers=auth_headers,
    )

    assert res.status_code == 403, res.text
    assert upload.await_count == 0 and send.await_count == 0


async def test_outside_the_window_the_send_is_refused_with_the_reason(
    client, auth_headers, db_session, tenant_with_credentials, provider
):
    from app.models.auth import User
    from app.models.crm import Contact
    from app.services.consent_service import ConsentService

    upload, send = provider
    owner = db_session.query(User).filter(User.tenant_id == tenant_with_credentials.id).first()
    contact = Contact(
        tenant_id=tenant_with_credentials.id,
        name="Quiet Customer",
        phone="+919444285542",
        owner_id=owner.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    ConsentService(db_session).record(
        tenant_with_credentials.id, contact.id, "whatsapp", "service", "granted",
        basis="implied_transaction",
    )

    invoice = await _invoice_with_document(
        client, db_session, auth_headers, tenant_with_credentials.id, contact.id
    )

    res = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/send-document",
        json={},
        headers=auth_headers,
    )

    assert res.status_code == 409, res.text
    assert "24 hours" in res.json()["detail"], res.text
    assert upload.await_count == 0 and send.await_count == 0


async def test_a_retry_with_the_same_key_sends_one_document(
    client, auth_headers, db_session, tenant_with_credentials, customer, provider
):
    upload, send = provider
    invoice = await _invoice_with_document(
        client, db_session, auth_headers, tenant_with_credentials.id, customer.id
    )
    headers = {**auth_headers, "Idempotency-Key": "send-invoice-once-1"}

    first = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/send-document",
        json={},
        headers=headers,
    )
    second = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/send-document",
        json={},
        headers=headers,
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json() == first.json()
    assert send.await_count == 1, "the customer got the invoice once"


async def test_an_invoice_we_issued_is_rendered_and_sent(
    client, auth_headers, db_session, tenant_with_credentials, customer, provider, monkeypatch
):
    """
    The customer asked for the invoice in the chat, and this workspace issued it.

    There is no uploaded file to send, so the PDF is rendered from the row at
    send time. What the customer receives is checked by its bytes, not by the
    name the code gave it.
    """
    from app.models.auth import User
    from app.services import invoice_issue
    from app.services.invoice_issue import IssueLine
    from app.models.tenant import Tenant

    upload, send = provider
    # The renderer needs the deploy image's system libraries; the rendering
    # itself is covered by test_invoice_pdf.py and by the pdf CI job, so here it
    # is replaced and the bytes are traced through the send.
    monkeypatch.setattr("app.services.invoice_email.render_pdf", lambda document: PDF)
    me = db_session.query(User).filter(User.tenant_id == tenant_with_credentials.id).first()
    tenant = db_session.query(Tenant).filter(Tenant.id == tenant_with_credentials.id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.currency = "INR"
    db_session.add(tenant)
    db_session.commit()

    customer.billing_state_code = "29"
    db_session.add(customer)
    db_session.commit()

    invoice = invoice_issue.issue(
        db_session,
        tenant_with_credentials.id,
        customer.id,
        [IssueLine("Consulting", Decimal("1"), Decimal("1000.00"), "998311", "HRS", 1800)],
    )

    res = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/send-document",
        json={"caption": "Here is your invoice."},
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["file_id"] is None, "a rendered invoice has no stored file behind it"
    assert body["filename"] == f"{invoice.invoice_number.replace('/', '-')}.pdf"
    assert body["to_number"] == PHONE

    uploaded = upload.await_args.kwargs
    assert uploaded["content"][:5] == b"%PDF-", uploaded["content"][:20]
    assert uploaded["mime_type"] == "application/pdf"
    assert uploaded["filename"] == body["filename"]


async def test_the_customer_is_told_what_arrived_without_opening_it(
    client, auth_headers, db_session, tenant_with_credentials, customer, provider, monkeypatch
):
    """No caption typed: the invoice number, the total and the due date go with it."""
    from datetime import datetime, timezone
    from app.models.auth import User
    from app.models.tenant import Tenant
    from app.services import invoice_issue
    from app.services.invoice_issue import IssueLine

    upload, send = provider
    monkeypatch.setattr("app.services.invoice_email.render_pdf", lambda document: PDF)
    me = db_session.query(User).filter(User.tenant_id == tenant_with_credentials.id).first()
    tenant = db_session.query(Tenant).filter(Tenant.id == tenant_with_credentials.id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.currency = "INR"
    customer.billing_state_code = "29"
    db_session.add_all([tenant, customer])
    db_session.commit()

    invoice = invoice_issue.issue(
        db_session,
        tenant_with_credentials.id,
        customer.id,
        [IssueLine("Consulting", Decimal("1"), Decimal("1000.00"), "998311", "HRS", 1800)],
        now=datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
    )

    invoice.due_date = datetime(2026, 12, 5, tzinfo=timezone.utc)
    db_session.add(invoice)
    db_session.commit()

    res = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/send-document",
        json={},
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    caption = res.json()["caption"]
    assert caption == f"Invoice {invoice.invoice_number} - 1,180.00, due 5 Dec 2026", caption
    assert send.await_args.kwargs["caption"] == caption


async def test_a_typed_caption_is_sent_as_typed(
    client, auth_headers, db_session, tenant_with_credentials, customer, provider, monkeypatch
):
    from app.models.auth import User
    from app.models.tenant import Tenant
    from app.services import invoice_issue
    from app.services.invoice_issue import IssueLine

    upload, send = provider
    monkeypatch.setattr("app.services.invoice_email.render_pdf", lambda document: PDF)
    me = db_session.query(User).filter(User.tenant_id == tenant_with_credentials.id).first()
    tenant = db_session.query(Tenant).filter(Tenant.id == tenant_with_credentials.id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.currency = "INR"
    customer.billing_state_code = "29"
    db_session.add_all([tenant, customer])
    db_session.commit()

    invoice = invoice_issue.issue(
        db_session,
        tenant_with_credentials.id,
        customer.id,
        [IssueLine("Consulting", Decimal("1"), Decimal("1000.00"), "998311", "HRS", 1800)],
    )

    res = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/send-document",
        json={"caption": "As promised, here it is."},
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    assert send.await_args.kwargs["caption"] == "As promised, here it is."
