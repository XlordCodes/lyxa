# tests/integration/test_receivables.py
"""
The receivables board: what is owed, to whom, and for how long.

This is the one screen where a wrong number costs the user credibility with a
customer, so the tests are about the number: it comes from the invoice rows, a
payment reduces it, a paid or cancelled invoice drops out, and another
workspace's invoice cannot contribute to it.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.core.roles import ROLE_MEMBER, ROLE_VIEWER
from app.models.crm import Contact
from app.models.finance import Invoice, Payment
from app.services import receivables

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def workspace(test_workspace):
    tenant, _roles = test_workspace
    return tenant


@pytest.fixture
def owner(make_workspace_user, workspace):
    from app.core.roles import ROLE_ADMIN

    return make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Owner")


def _contact(db, tenant_id, owner_id, phone="+919000000401"):
    contact = Contact(tenant_id=tenant_id, name="Rao Traders", phone=phone, owner_id=owner_id)
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _invoice(db, tenant_id, contact_id, total, *, status="issued", currency="INR", due_days_ago=5, cancelled=False):
    invoice = Invoice(
        tenant_id=tenant_id,
        contact_id=contact_id,
        total_amount=Decimal(total),
        currency=currency,
        status=status,
        invoice_number=f"T/{contact_id}/{total}"[:16],
        due_date=NOW - timedelta(days=due_days_ago),
        cancelled_at=NOW if cancelled else None,
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


def test_the_total_comes_from_the_invoices_and_payments(db_session, workspace, owner):
    contact = _contact(db_session, workspace.id, owner.id)
    first = _invoice(db_session, workspace.id, contact.id, "1000.00", due_days_ago=20)
    _invoice(db_session, workspace.id, contact.id, "500.00", due_days_ago=3)
    db_session.add(
        Payment(tenant_id=workspace.id, invoice_id=first.id, amount=Decimal("400.00"))
    )
    db_session.commit()

    computed = receivables.board(db_session, workspace.id, now=NOW)

    assert len(computed["rows"]) == 1, computed["rows"]
    row = computed["rows"][0]
    assert row["outstanding"] == Decimal("1100.00"), row["outstanding"]
    assert row["invoice_count"] == 2
    assert row["oldest_days"] == 20, "the age is the oldest unpaid invoice's"
    assert computed["totals"] == [{"currency": "INR", "outstanding": Decimal("1100.00")}]


def test_a_paid_or_cancelled_invoice_drops_out(db_session, workspace, owner):
    contact = _contact(db_session, workspace.id, owner.id)
    paid = _invoice(db_session, workspace.id, contact.id, "700.00", due_days_ago=10)
    db_session.add(Payment(tenant_id=workspace.id, invoice_id=paid.id, amount=Decimal("700.00")))
    _invoice(db_session, workspace.id, contact.id, "900.00", due_days_ago=10, cancelled=True)
    _invoice(db_session, workspace.id, contact.id, "300.00", status="draft", due_days_ago=10)
    db_session.commit()

    computed = receivables.board(db_session, workspace.id, now=NOW)

    assert computed["rows"] == [], computed["rows"]
    assert computed["totals"] == []


async def test_another_workspaces_invoice_cannot_contribute(
    client, headers_for, make_workspace_user, workspace, owner, db_session
):
    mine = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Mine")
    contact = _contact(db_session, workspace.id, owner.id)
    _invoice(db_session, workspace.id, contact.id, "250.00", due_days_ago=2)

    # A second workspace with its own customer and a much larger invoice.
    theirs = make_workspace_user(role=ROLE_MEMBER, name="Theirs")
    assert theirs.tenant_id != workspace.id
    their_contact = _contact(db_session, theirs.tenant_id, theirs.id, phone="+919000000402")
    _invoice(db_session, theirs.tenant_id, their_contact.id, "99999.00", due_days_ago=2)

    res = await client.get("/v1/api/finance/receivables", headers=headers_for(mine))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["totals"] == [{"currency": "INR", "outstanding": "250.00"}], body["totals"]
    assert [row["contact_id"] for row in body["rows"]] == [contact.id]


async def test_a_viewer_does_not_read_the_ledger(
    client, headers_for, make_workspace_user, workspace, owner, db_session
):
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")
    contact = _contact(db_session, workspace.id, owner.id)
    _invoice(db_session, workspace.id, contact.id, "250.00")

    refused = await client.get("/v1/api/finance/receivables", headers=headers_for(viewer))
    assert refused.status_code == 403, refused.text


def test_two_currencies_are_two_totals(db_session, workspace, owner):
    """An amount in rupees and an amount in dollars do not add up to anything."""
    contact = _contact(db_session, workspace.id, owner.id)
    _invoice(db_session, workspace.id, contact.id, "1000.00", currency="INR")
    _invoice(db_session, workspace.id, contact.id, "100.00", currency="USD")

    computed = receivables.board(db_session, workspace.id, now=NOW)

    assert {total["currency"] for total in computed["totals"]} == {"INR", "USD"}
    assert len(computed["rows"]) == 2, "one customer, two currencies, two rows"
