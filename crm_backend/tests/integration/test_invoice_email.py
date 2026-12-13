# tests/integration/test_invoice_email.py
"""
Emailing an issued invoice, with the invoice as the PDF.

The one kind of invoice this product makes itself was the one it could not send:
the send path attaches a stored file, and an issued invoice has none.

What is checked here is the attachment, because that is the part a person cannot
see until the customer opens the mail: the payload carries one file, it is named
after the serial, and its bytes are a PDF.
"""

import base64
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.models.crm import Contact
from app.services import invoice_email, invoice_issue
from app.services.invoice_issue import IssueLine

pytestmark = pytest.mark.asyncio

MOMENT = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def sent(monkeypatch):
    sent: list[dict] = []

    def _send(self, **kwargs):
        sent.append(kwargs)
        return {"id": "stub"}

    monkeypatch.setattr("app.services.email_service.Emailer.send_mail", _send)
    return sent


def _workspace(db, user):
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.currency = "INR"
    db.commit()
    db.refresh(tenant)
    return tenant


def _contact(db, user, email="ananya@example.com"):
    contact = Contact(
        tenant_id=user.tenant_id,
        name="Ananya Rao",
        email=email,
        owner_id=user.id,
        billing_state_code="29",
        billing_address="4 Residency Road, Bengaluru",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _issued(db, user, contact):
    return invoice_issue.issue(
        db,
        user.tenant_id,
        contact.id,
        [IssueLine("Consulting", Decimal("1"), Decimal("1000.00"), "998311", "HRS", 1800)],
        now=MOMENT,
    )


async def test_the_email_carries_the_invoice_as_a_pdf(db_session, make_workspace_user, sent):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    invoice = _issued(db_session, me, contact)

    recipient = invoice_email.send(db_session, me.tenant_id, invoice.id)

    assert recipient == "ananya@example.com"
    assert len(sent) == 1
    attachments = sent[0]["attachments"]
    assert len(attachments) == 1, attachments
    assert attachments[0]["filename"] == f"{invoice.invoice_number.replace('/', '-')}.pdf"
    content = base64.b64decode(attachments[0]["content"])
    assert content[:5] == b"%PDF-", content[:20]


async def test_an_imported_invoice_is_not_sent_through_this_path(
    db_session, make_workspace_user, sent
):
    """There is no PDF of ours to render for a document somebody else issued."""
    from app.models.finance import Invoice

    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    imported = Invoice(
        tenant_id=me.tenant_id,
        contact_id=contact.id,
        total_amount=Decimal("1000.00"),
        currency="INR",
        status="draft",
        document_issuer="Tally",
        document_number="TAL/1",
    )
    db_session.add(imported)
    db_session.commit()
    db_session.refresh(imported)

    with pytest.raises(invoice_email.InvoiceEmailRefused) as refused:
        invoice_email.send(db_session, me.tenant_id, imported.id)
    assert "send that document instead" in str(refused.value)
    assert sent == []


async def test_a_voided_invoice_is_not_emailed(db_session, make_workspace_user, sent):
    """A cancelled invoice is not sent as if it were owed."""
    from app.services.finance_service import FinanceService

    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    invoice = _issued(db_session, me, contact)
    FinanceService(db_session).void_invoice(
        me.tenant_id, invoice.id, reason="Wrong customer", actor_id=me.id
    )

    with pytest.raises(invoice_email.InvoiceEmailRefused) as refused:
        invoice_email.send(db_session, me.tenant_id, invoice.id)
    assert "voided" in str(refused.value)
    assert sent == []


async def test_a_customer_with_no_address_is_refused(db_session, make_workspace_user, sent):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me, email=None)
    invoice = _issued(db_session, me, contact)

    with pytest.raises(invoice_email.InvoiceEmailRefused) as refused:
        invoice_email.send(db_session, me.tenant_id, invoice.id)
    assert "no email address" in str(refused.value)
    assert sent == []
