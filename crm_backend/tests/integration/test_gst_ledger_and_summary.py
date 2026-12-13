# tests/integration/test_gst_ledger_and_summary.py
"""
Tax as a liability on the ledger, and the period summary a return is built from.

Two questions, both of which a single total cannot answer:

- What did issuing this invoice do to the books? Money owed to us, revenue
  earned, and tax owed to the government are three facts, and only the third is
  what a return reports.
- For a month, how much tax was charged at each rate, and how much of it went
  out as CGST and SGST rather than IGST?

The summary reads invoice lines, not the ledger: the ledger knows the total tax
and the lines know the split.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models.finance import Invoice, InvoiceItem, LedgerEntry
from app.services import gst_summary, invoice_issue
from app.services.invoice_issue import IssueLine

pytestmark = pytest.mark.asyncio

MOMENT = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)


def _workspace(db, user, **overrides):
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    fields = dict(
        legal_name="Northstar Trading",
        gstin="33AABCN1234M1Z5",
        state_code="33",
        address_line1="12 Mount Road",
        city="Chennai",
        currency="INR",
    )
    fields.update(overrides)
    for key, value in fields.items():
        setattr(tenant, key, value)
    db.commit()
    db.refresh(tenant)
    return tenant


def _contact(db, user, **overrides):
    from app.models.crm import Contact

    fields = dict(
        tenant_id=user.tenant_id,
        name="Ananya Rao",
        owner_id=user.id,
        billing_state_code="29",
    )
    fields.update(overrides)
    contact = Contact(**fields)
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _line(rate=1800, price="500.00"):
    return IssueLine("Consulting", Decimal("1"), Decimal(price), "998311", "HRS", rate)


async def test_issuing_an_invoice_writes_three_entries_that_balance(
    db_session, make_workspace_user
):
    """
    Debit what is owed to us; credit revenue and tax separately.

    The old shape wrote one debit for the total, which made the tax
    indistinguishable from revenue in the only place the books are kept.
    """
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)

    invoice = invoice_issue.issue(
        db_session, me.tenant_id, contact.id, [_line()], now=MOMENT
    )

    entries = (
        db_session.query(LedgerEntry)
        .filter(LedgerEntry.tenant_id == me.tenant_id, LedgerEntry.reference_id == invoice.id)
        .all()
    )
    by_account = {entry.account: entry for entry in entries}

    assert set(by_account) == {"receivable", "revenue", "tax_payable"}
    assert by_account["receivable"].transaction_type == "debit"
    assert by_account["receivable"].amount == invoice.total_amount
    assert by_account["revenue"].amount == invoice.subtotal
    assert by_account["tax_payable"].amount == invoice.tax_total
    assert by_account["receivable"].amount == (
        by_account["revenue"].amount + by_account["tax_payable"].amount
    )


async def test_the_summary_splits_by_rate_and_by_intra_against_inter(
    db_session, make_workspace_user
):
    """Two rates, one inside the state and one outside it, one month."""
    me = make_workspace_user()
    _workspace(db_session, me)
    outside = _contact(db_session, me, name="Karnataka buyer", billing_state_code="29")
    inside = _contact(db_session, me, name="Chennai buyer", billing_state_code="33")

    invoice_issue.issue(db_session, me.tenant_id, outside.id, [_line(1800, "1000.00")], now=MOMENT)
    invoice_issue.issue(db_session, me.tenant_id, inside.id, [_line(500, "2000.00")], now=MOMENT)

    summary = gst_summary.summarise(
        db_session,
        me.tenant_id,
        datetime(2026, 12, 1, tzinfo=timezone.utc),
        datetime(2027, 1, 1, tzinfo=timezone.utc),
    )

    assert summary.invoice_count == 2
    assert summary.taxable_value == Decimal("3000.00")
    assert summary.igst == Decimal("180.00")
    assert summary.cgst == Decimal("50.00")
    assert summary.sgst == Decimal("50.00")
    assert summary.tax_total == Decimal("280.00")

    rates = {row.tax_rate_bp: row for row in summary.rows()}
    assert set(rates) == {1800, 500}
    assert rates[1800].igst == Decimal("180.00")
    assert rates[500].cgst == Decimal("50.00")


async def test_a_cancelled_invoice_charges_no_tax(db_session, make_workspace_user):
    """A cancelled invoice keeps its serial and contributes nothing to a return."""
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)

    invoice = invoice_issue.issue(db_session, me.tenant_id, contact.id, [_line()], now=MOMENT)
    invoice.cancelled_at = MOMENT
    invoice.void_reason = "Raised against the wrong customer"
    db_session.commit()

    summary = gst_summary.summarise(
        db_session,
        me.tenant_id,
        datetime(2026, 12, 1, tzinfo=timezone.utc),
        datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    assert summary.invoice_count == 0
    assert summary.tax_total == Decimal("0")


async def test_a_period_boundary_does_not_double_count(db_session, make_workspace_user):
    """Two consecutive months, one invoice on the boundary: claimed once."""
    me = make_workspace_user()
    _workspace(db_session, me)
    contact = _contact(db_session, me)

    boundary = datetime(2026, 12, 31, 18, 30, tzinfo=timezone.utc)  # 00:00 IST, 1 Jan
    invoice_issue.issue(db_session, me.tenant_id, contact.id, [_line()], now=boundary)

    december = gst_summary.summarise(
        db_session,
        me.tenant_id,
        datetime(2026, 12, 1, tzinfo=timezone.utc),
        datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    january = gst_summary.summarise(
        db_session,
        me.tenant_id,
        datetime(2027, 1, 1, tzinfo=timezone.utc),
        datetime(2027, 2, 1, tzinfo=timezone.utc),
    )

    assert december.invoice_count + january.invoice_count == 1
