# tests/integration/test_invoice_history.py
"""
Every money change on an invoice, as the database recorded it.

The point of these tests is not that a row appears after a change a test made.
It is that a change cannot be made without one: the rows are written by triggers
on the tables, so an update through raw SQL, skipping every service in the
application, still leaves the old value next to the new one. The last two tests
are the ones that matter - a change with no service in the path, and a trail
that refuses to be edited.
"""
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.models.crm import Contact
from app.models.finance import Invoice, InvoiceHistory, InvoiceItem

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(test_workspace):
    tenant, _roles = test_workspace
    return tenant


@pytest.fixture
def owner(make_workspace_user, workspace):
    return make_workspace_user(role="admin", tenant_id=workspace.id, name="Owner")


@pytest.fixture
def contact(db_session, workspace, owner):
    row = Contact(
        tenant_id=workspace.id,
        name="Ananya Rao",
        owner_id=owner.id,
        billing_state_code="29",
    )
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


def _invoice(db_session, workspace, contact, total="1180.00"):
    invoice = Invoice(
        tenant_id=workspace.id,
        contact_id=contact.id,
        total_amount=Decimal(total),
        currency="INR",
        status="draft",
    )
    db_session.add(invoice)
    db_session.commit()
    db_session.refresh(invoice)
    return invoice


def _rows(db_session, invoice):
    return (
        db_session.query(InvoiceHistory)
        .filter(InvoiceHistory.invoice_id == invoice.id)
        .order_by(InvoiceHistory.id)
        .all()
    )


async def test_creating_an_invoice_records_the_amount(db_session, workspace, owner, contact):
    invoice = _invoice(db_session, workspace, contact)

    rows = _rows(db_session, invoice)
    assert len(rows) == 1, rows
    assert rows[0].action == "created"
    assert rows[0].entity == "invoice"
    assert rows[0].before is None
    assert rows[0].after["total_amount"] == "1180.00"
    assert rows[0].tenant_id == workspace.id


async def test_a_line_item_change_keeps_both_values(db_session, workspace, owner, contact):
    invoice = _invoice(db_session, workspace, contact)
    item = InvoiceItem(
        invoice_id=invoice.id,
        tenant_id=workspace.id,
        description="Consulting",
        quantity=Decimal("2"),
        unit_price=Decimal("500.00"),
    )
    db_session.add(item)
    db_session.commit()
    db_session.refresh(item)

    item.unit_price = Decimal("650.00")
    db_session.commit()

    rows = [row for row in _rows(db_session, invoice) if row.entity == "invoice_item"]
    created, updated = rows[0], rows[-1]
    assert created.action == "created"
    assert created.after["unit_price"] == "500.00"
    assert updated.action == "updated"
    assert updated.before["unit_price"] == "500.00"
    assert updated.after["unit_price"] == "650.00"
    assert updated.entity_id == item.id


async def test_a_payment_is_recorded_with_what_it_was(db_session, workspace, owner, contact):
    invoice = _invoice(db_session, workspace, contact)

    db_session.execute(
        text(
            "INSERT INTO payments (tenant_id, invoice_id, amount, method) "
            "VALUES (:t, :i, 500.00, 'cash')"
        ),
        {"t": workspace.id, "i": invoice.id},
    )
    db_session.commit()

    rows = [row for row in _rows(db_session, invoice) if row.entity == "payment"]
    assert rows and rows[0].action == "created"
    assert str(rows[0].after["amount"]).startswith("500")


async def test_a_change_with_no_service_in_the_path_still_leaves_a_row(
    db_session, workspace, owner, contact
):
    """
    The one that matters: raw SQL, no service, no audit call. The trigger writes
    the row because the table does, not because a caller remembered.
    """
    invoice = _invoice(db_session, workspace, contact)

    db_session.execute(
        text("UPDATE invoices SET total_amount = 999.00 WHERE id = :i"),
        {"i": invoice.id},
    )
    db_session.commit()

    rows = _rows(db_session, invoice)
    last = rows[-1]
    assert last.action == "updated"
    assert last.before["total_amount"] == "1180.00"
    assert last.after["total_amount"] == "999.00"


async def test_an_update_that_changes_no_money_writes_nothing(
    db_session, workspace, owner, contact
):
    """A touch that changes nothing is not a money change and must not fill the trail."""
    invoice = _invoice(db_session, workspace, contact)
    before_count = len(_rows(db_session, invoice))

    db_session.execute(
        text("UPDATE invoices SET updated_at = now() WHERE id = :i"),
        {"i": invoice.id},
    )
    db_session.commit()

    assert len(_rows(db_session, invoice)) == before_count


async def test_the_trail_cannot_be_edited_or_deleted(
    client, headers_for, db_session, workspace, owner, contact
):
    invoice = _invoice(db_session, workspace, contact)
    row_id = _rows(db_session, invoice)[0].id

    with pytest.raises(Exception) as edit:
        db_session.execute(
            text("UPDATE invoice_history SET after = '{}'::jsonb WHERE id = :i"),
            {"i": row_id},
        )
        db_session.commit()
    assert "append only" in str(edit.value).lower()
    db_session.rollback()

    with pytest.raises(Exception) as removal:
        db_session.execute(text("DELETE FROM invoice_history WHERE id = :i"), {"i": row_id})
        db_session.commit()
    assert "append only" in str(removal.value).lower()
    db_session.rollback()


async def test_the_history_endpoint_says_who_and_what(
    client, headers_for, db_session, workspace, owner, contact
):
    invoice = _invoice(db_session, workspace, contact)

    response = await client.get(
        f"/v1/api/finance/invoices/{invoice.id}/history", headers=headers_for(owner)
    )

    assert response.status_code == 200, response.text
    rows = response.json()
    assert rows and rows[0]["action"] == "created"
    assert rows[0]["after"]["total_amount"] == "1180.00"
    assert rows[0]["changed_at"]


async def test_another_workspace_cannot_read_the_history(
    client, headers_for, db_session, workspace, owner, contact, make_workspace_user
):
    invoice = _invoice(db_session, workspace, contact)
    other = make_workspace_user(role="admin", name="Other")

    response = await client.get(
        f"/v1/api/finance/invoices/{invoice.id}/history", headers=headers_for(other)
    )

    assert response.status_code == 404, response.text
