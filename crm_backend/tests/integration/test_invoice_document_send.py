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
PHONE = "+919000000001"


# ---------------------------------------------------------------------------
# The API answers as the product's role; the seeding happens on the owner
# connection, because creating a workspace and its first rows is cross-tenant
# work by nature. These fixtures shadow the suite-wide `client` and `db_session`
# for this file only, so every test below runs under the row level security
# policy without a line of the test bodies changing.
# ---------------------------------------------------------------------------


@pytest.fixture
def seeded(app_role_client, mock_celery_tasks):
    """A workspace with WhatsApp credentials, its admin, and a customer.

    ``mock_celery_tasks`` is requested by name rather than relied on as an
    autouse fixture: saving the incoming message queues an AI task, and with the
    stub not yet in place that call went to a real broker and failed the setup.
    """
    from app.authentication.hashing import hash_password
    from app.core.roles import ROLE_ADMIN, seed_workspace_roles
    from app.models.auth import User
    from app.models.crm import Contact
    from app.models.tenant import Tenant
    from app.services.chat_service import ChatService
    from app.services.consent_service import ConsentService

    client, owner_session = app_role_client
    tenant = Tenant(name=f"Docs {uuid.uuid4().hex[:6]}", currency="INR")
    tenant.legal_name = "Docs Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.wa_phone_number_id = "1234567890"
    tenant.wa_access_token = "test-token"
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)

    roles = seed_workspace_roles(owner_session, tenant.id)
    user = User(
        email=f"docs_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name="Docs Admin",
        tenant_id=tenant.id,
        role_id=roles[ROLE_ADMIN].id,
    )
    owner_session.add(user)
    owner_session.commit()
    owner_session.refresh(user)

    contact = Contact(
        tenant_id=tenant.id,
        name="Invoiced Customer",
        phone=PHONE,
        email=f"inv_{uuid.uuid4().hex[:8]}@example.com",
        owner_id=user.id,
    )
    owner_session.add(contact)
    owner_session.commit()
    owner_session.refresh(contact)

    ConsentService(owner_session).record(
        tenant.id, contact.id, "whatsapp", "service", "granted",
        basis="implied_transaction",
    )
    ChatService(owner_session).save_incoming(
        tenant.id, PHONE, "Please send the invoice when it is ready."
    )
    return client, owner_session, tenant, user, contact


@pytest.fixture
def client(seeded):
    return seeded[0]


@pytest.fixture
def db_session(seeded):
    return seeded[1]


@pytest.fixture
def tenant_with_credentials(seeded):
    return seeded[2]


@pytest.fixture
def customer(seeded):
    return seeded[4]


@pytest.fixture
def auth_headers(seeded, headers_for):
    return headers_for(seeded[3])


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
def document_message_id():
    """A unique id per test, because these rows are really committed now.

    The mock used to return a fixed "wamid.DOC1". Under the shared transaction
    that never mattered, because each test rolled back; on the owner connection
    the row survives and the next test's insert collides with it. The provider
    mints a unique id for every message, so the mock should too.
    """
    return f"wamid.DOC{uuid.uuid4().hex[:10]}"


@pytest.fixture
def provider(monkeypatch, document_message_id):
    """The two provider calls, recorded instead of made."""

    upload = AsyncMock(return_value="media-abc123")
    send = AsyncMock(return_value={"messages": [{"id": document_message_id}]})
    monkeypatch.setattr(whatsapp_client, "upload_media", upload)
    monkeypatch.setattr(whatsapp_client, "send_document_message", send)
    return upload, send


async def test_the_document_goes_by_uploaded_id_and_keeps_its_name(
    client, auth_headers, db_session, tenant_with_credentials, customer, provider,
    document_message_id,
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
    assert body["provider_message_id"] == document_message_id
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
    client, auth_headers, db_session, tenant_with_credentials, customer, provider,
    document_message_id,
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
            ChatMessage.message_id == document_message_id,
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
        phone="+919000000002",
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


async def test_a_number_not_on_whatsapp_is_refused_in_our_words_and_noted(
    client, auth_headers, db_session, tenant_with_credentials, customer, provider
):
    """
    The class: a surface that shows the transport's words instead of the
    product's.

    This route passed Meta's own text through - "(#131026) Message
    undeliverable" - which names neither the number nor what to do about it,
    and it recorded nothing, so the one dialog that had just proved the number
    cannot receive was the one that did not write it down. It now answers in the
    product's sentence and notes the fact on the customer record, so the next
    send warns before the button.
    """
    from app.integrations.whatsapp_client import WhatsAppAPIError
    from app.models.crm import Contact

    upload, send = provider
    send.side_effect = WhatsAppAPIError(
        "(#131026) Message undeliverable", code=131026, status_code=400
    )
    invoice = await _invoice_with_document(
        client, db_session, auth_headers, tenant_with_credentials.id, customer.id
    )

    res = await client.post(
        f"/v1/api/finance/invoices/{invoice.id}/send-document",
        json={},
        headers=auth_headers,
    )

    assert res.status_code == 400, res.text
    sentence = res.json()["detail"]
    assert "is not on WhatsApp" in sentence, sentence
    assert customer.phone in sentence, sentence
    assert "131026" not in sentence, "Meta's code is not a sentence a person reads"

    db_session.expire_all()
    noted = db_session.query(Contact).filter(Contact.id == customer.id).one()
    assert noted.whatsapp_state == "not_on"

    # And the invoice carries it, which is how the dialog warns next time.
    listed = await client.get(
        f"/v1/api/finance/invoices/{invoice.id}", headers=auth_headers
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["contact_whatsapp_state"] == "not_on", listed.text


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


async def test_the_policy_hides_another_workspaces_invoice_document(seeded):
    """The policy, not the send route's own scoping.

    Every test above proves the send is confined to the caller's workspace. This
    asks the database: an ordinary app-role session with a tenant set sees its own
    invoice and not another workspace's.
    """
    from sqlalchemy import text

    from app.models.finance import Invoice
    from app.models.tenant import Tenant
    from tests.conftest import app_role_sessionmaker

    _, owner_session, mine, _, my_contact = seeded
    other = Tenant(name=f"Docs {uuid.uuid4().hex[:6]}", currency="INR")
    owner_session.add(other)
    owner_session.commit()
    owner_session.refresh(other)
    their_contact = CustomerLike(other.id)
    owner_session.add(their_contact)
    owner_session.commit()
    owner_session.refresh(their_contact)

    my_invoice = Invoice(
        tenant_id=mine.id, contact_id=my_contact.id,
        total_amount=Decimal("1180.00"), status="draft",
    )
    their_invoice = Invoice(
        tenant_id=other.id, contact_id=their_contact.id,
        total_amount=Decimal("1180.00"), status="draft",
    )
    owner_session.add_all([my_invoice, their_invoice])
    owner_session.commit()

    engine, Session = app_role_sessionmaker()
    try:
        with Session() as db:
            db.execute(
                text("SELECT set_config('app.current_tenant', :tenant, true)"),
                {"tenant": str(mine.id)},
            )
            seen = db.execute(
                text("SELECT count(*) FROM invoices WHERE id = :id"), {"id": my_invoice.id}
            ).scalar()
            hidden = db.execute(
                text("SELECT count(*) FROM invoices WHERE id = :id"), {"id": their_invoice.id}
            ).scalar()
    finally:
        engine.dispose()

    assert seen == 1, "the app role cannot see this workspace's own invoice"
    assert hidden == 0, (
        "the app role read another workspace's invoice with its own tenant set: "
        f"{hidden}. Row level security is not enforcing the policy."
    )


def CustomerLike(tenant_id: int):
    from app.models.crm import Contact

    return Contact(
        tenant_id=tenant_id,
        name="Other Customer",
        phone=PHONE,
        email=f"other_{uuid.uuid4().hex[:8]}@example.com",
    )
