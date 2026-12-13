# tests/integration/test_void_invoice.py
"""
Voiding an invoice we issued, without losing the serial.

A number issued under a consecutive-serial rule cannot simply disappear: a
missing number is worse than one marked cancelled, and a number reused is a
document two buyers can point at. So the row keeps its serial, records when and
why it was voided, and stops counting towards output tax.

Three refusals, each a sentence rather than a silent success:
- an invoice we did not issue has no serial of ours to void;
- an already-voided invoice is refused, not stamped twice;
- an invoice with money against it cannot be voided, because refunds are not in
  this build and voiding a paid invoice is a refund with extra steps.
"""

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.models.crm import Contact
from app.models.finance import Invoice, Payment
from app.services import gst_summary, invoice_issue
from app.services.finance_service import FinanceService
from app.services.invoice_issue import IssueLine

pytestmark = pytest.mark.asyncio

MOMENT = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)


def _workspace(db, user):
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.currency = "INR"
    db.commit()
    db.refresh(tenant)
    return tenant


def _contact(db, user):
    contact = Contact(
        tenant_id=user.tenant_id,
        name="Ananya Rao",
        owner_id=user.id,
        billing_state_code="29",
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


async def test_voiding_keeps_the_serial_and_records_the_reason(
    db_session, make_workspace_user
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    invoice = _issued(db_session, me, contact)
    number = invoice.invoice_number

    voided = FinanceService(db_session).void_invoice(
        me.tenant_id, invoice.id, reason="Raised against the wrong customer", actor_id=me.id
    )

    assert voided.invoice_number == number, "the serial must not change or vanish"
    assert voided.cancelled_at is not None
    assert voided.void_reason == "Raised against the wrong customer"
    assert voided.status == "cancelled"

    # And it stops counting towards output tax, because it charged none.
    summary = gst_summary.summarise(
        db_session,
        me.tenant_id,
        datetime(2026, 12, 1, tzinfo=timezone.utc),
        datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    assert summary.invoice_count == 0

    # The books are untouched: the three entries issuing wrote are still there,
    # voiding wrote no fourth, and they still balance.
    from decimal import Decimal as D

    from app.models.finance import LedgerEntry

    entries = (
        db_session.query(LedgerEntry)
        .filter(LedgerEntry.tenant_id == me.tenant_id, LedgerEntry.reference_id == invoice.id)
        .all()
    )
    by_account = {entry.account: entry for entry in entries}
    assert set(by_account) == {"receivable", "revenue", "tax_payable"}
    assert by_account["receivable"].amount == (
        by_account["revenue"].amount + by_account["tax_payable"].amount
    )
    assert len(entries) == 3, "voiding must not write a fourth entry"


async def test_a_voided_number_is_not_handed_out_again(db_session, make_workspace_user):
    """The next invoice takes the next serial, not the one the void left behind."""
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)

    first = _issued(db_session, me, contact)
    FinanceService(db_session).void_invoice(me.tenant_id, first.id, reason="Wrong customer", actor_id=me.id)
    second = _issued(db_session, me, contact)

    assert second.invoice_number != first.invoice_number
    assert second.invoice_number.endswith("/0002")


async def test_an_imported_invoice_cannot_be_voided(db_session, make_workspace_user):
    """This product never owned that number, so voiding it would say nothing true."""
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)

    imported = Invoice(
        tenant_id=me.tenant_id,
        contact_id=contact.id,
        total_amount=Decimal("1000.00"),
        currency="INR",
        status="draft",
        document_issuer="Tally Solutions",
        document_number="TAL/2026-27/0042",
    )
    db_session.add(imported)
    db_session.commit()
    db_session.refresh(imported)

    with pytest.raises(ValueError) as refused:
        FinanceService(db_session).void_invoice(me.tenant_id, imported.id, reason="Mistake", actor_id=me.id)
    assert "no serial of ours" in str(refused.value)


async def test_voiding_twice_is_refused(db_session, make_workspace_user):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    invoice = _issued(db_session, me, contact)

    service = FinanceService(db_session)
    service.void_invoice(me.tenant_id, invoice.id, reason="Wrong customer", actor_id=me.id)

    with pytest.raises(ValueError) as refused:
        service.void_invoice(me.tenant_id, invoice.id, reason="Wrong customer again", actor_id=me.id)
    assert "already voided" in str(refused.value)


async def test_an_invoice_with_money_against_it_cannot_be_voided(
    db_session, make_workspace_user
):
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)
    invoice = _issued(db_session, me, contact)

    db_session.add(
        Payment(
            tenant_id=me.tenant_id,
            invoice_id=invoice.id,
            amount=Decimal("100.00"),
            method="bank_transfer",
        )
    )
    db_session.commit()

    with pytest.raises(ValueError) as refused:
        FinanceService(db_session).void_invoice(me.tenant_id, invoice.id, reason="Wrong customer", actor_id=me.id)
    assert "payment" in str(refused.value)
