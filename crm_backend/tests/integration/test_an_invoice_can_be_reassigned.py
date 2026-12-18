"""
The delete refusal's instruction now has a door behind it.

Deleting a customer with invoices in their name is refused with "Void or reassign
them before deleting the customer". Voiding is only right for an invoice that was
issued in error, so the useful half of that sentence was the reassignment - and
there was no way to reassign an invoice anywhere in the product. A refusal that
names an action nobody can take is a dead end wearing a helpful sentence.

So: an invoice can be moved to another customer in the workspace, with the move in
the trail, and then the customer it left can be deleted. That last step is the
point - it is the instruction working end to end.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from tests.conftest import confirmed

pytestmark = pytest.mark.asyncio


def _customer(db, tenant_id, owner_id, name="Asha Rao"):
    from app.models.crm import Contact

    contact = Contact(
        tenant_id=tenant_id,
        name=f"{name} {uuid.uuid4().hex[:4]}",
        email=f"{uuid.uuid4().hex[:8]}@buyer.example",
        owner_id=owner_id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _invoice(db, tenant_id, contact_id):
    from decimal import Decimal

    from app.models.finance import Invoice

    invoice = Invoice(tenant_id=tenant_id, contact_id=contact_id, total_amount=Decimal("1200.00"))
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


async def test_an_invoice_moves_to_another_customer_and_says_so(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    old = _customer(db_session, me.tenant_id, me.id, "Old Customer")
    new = _customer(db_session, me.tenant_id, me.id, "New Customer")
    invoice = _invoice(db_session, me.tenant_id, old.id)

    res = await client.patch(
        f"/v1/api/finance/invoices/{invoice.id}/customer",
        json={"contact_id": new.id},
        headers=headers_for(me),
    )
    assert res.status_code == 200, res.text
    assert res.json()["contact_id"] == new.id

    row = db_session.execute(
        text(
            "SELECT changes FROM audit_logs WHERE entity = 'Invoice' AND entity_id = :id "
            "AND action = 'reassign'"
        ),
        {"id": invoice.id},
    ).mappings().first()
    assert row is not None, "the reassignment left no row in the trail"
    assert row["changes"]["contact_id"] == {"old": old.id, "new": new.id}, row["changes"]


async def test_the_customer_can_be_deleted_once_the_invoice_moved(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    old = _customer(db_session, me.tenant_id, me.id, "Leaving Customer")
    new = _customer(db_session, me.tenant_id, me.id, "Staying Customer")
    invoice = _invoice(db_session, me.tenant_id, old.id)

    moved = await client.patch(
        f"/v1/api/finance/invoices/{invoice.id}/customer",
        json={"contact_id": new.id},
        headers=headers_for(me),
    )
    assert moved.status_code == 200, moved.text

    deleted = await client.delete(f"/v1/api/contacts/{old.id}", headers=confirmed(headers_for(me)))
    assert deleted.status_code in (200, 204), deleted.text
    # The move stuck: the invoice belongs to the customer it was moved to, not
    # to the one who was deleted.
    db_session.expire_all()
    assert (
        db_session.execute(
            text("SELECT contact_id FROM invoices WHERE id = :id"), {"id": invoice.id}
        ).scalar_one()
        == new.id
    )


async def test_a_customer_in_another_workspace_is_not_a_place_to_move_an_invoice(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    other = make_workspace_user(name="Other Owner")
    mine = _customer(db_session, me.tenant_id, me.id)
    theirs = _customer(db_session, other.tenant_id, other.id)
    invoice = _invoice(db_session, me.tenant_id, mine.id)

    res = await client.patch(
        f"/v1/api/finance/invoices/{invoice.id}/customer",
        json={"contact_id": theirs.id},
        headers=headers_for(me),
    )
    assert res.status_code == 409, res.text
    db_session.expire_all()
    assert (
        db_session.execute(
            text("SELECT contact_id FROM invoices WHERE id = :id"), {"id": invoice.id}
        ).scalar()
        == mine.id
    )
