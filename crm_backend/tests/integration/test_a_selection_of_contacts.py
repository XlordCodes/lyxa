# tests/integration/test_a_selection_of_contacts.py
"""
Acting on a selection of customers.

The leads screens have had bulk actions for a while; contacts had export and a
single delete, so a list that came out of an import had to be worked through one
row at a time.

Three rules, and the first is the one the rest hangs on:

- **A selection is all or nothing.** If any id is not a live contact in this
  workspace, nothing is applied and the answer is the same 404 a made-up id gets.
  Skipping the stranger and changing the rest would let a caller learn which ids
  are real by watching what changed.
- **A delete refuses before it deletes.** A customer with deals in the pipeline or
  a live invoice schedule cannot be deleted one at a time, so it cannot be deleted
  in a selection either, and the refusal names them.
- **Deleting a selection does the same things a single delete does.** A lead
  pointing at the customer is detached, and an invoice keeps the name it was issued
  under.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.models.crm import Contact, Deal, Lead
from app.models.finance import Invoice
from app.models.tag import Tag, TagLink
from tests.conftest import confirmed
from tests.stages import stage_id_for

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(test_workspace, db_session):
    tenant, _roles = test_workspace
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


def _colleague(db_session, tenant_id: int):
    """A second person in the workspace, so an assign has somewhere to go."""
    from app.models.auth import User

    row = User(
        tenant_id=tenant_id,
        email=f"colleague-{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        name="Colleague",
    )
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


def _contact(db_session, tenant_id: int, owner_id: int, name="Asha"):
    row = Contact(
        tenant_id=tenant_id,
        name=name,
        phone=f"+9198{uuid.uuid4().int % 10**8:08d}",
        owner_id=owner_id,
    )
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


async def test_a_selection_can_be_handed_to_one_person(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """The bulk edit that makes sense: twenty customers, one colleague."""
    colleague = _colleague(db_session, workspace.id)
    one = _contact(db_session, workspace.id, test_user.id, "Asha")
    two = _contact(db_session, workspace.id, test_user.id, "Bala")

    res = await client.post(
        "/v1/api/contacts/bulk-assign",
        json={"contact_ids": [one.id, two.id], "owner_id": colleague.id},
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    assert res.json()["affected"] == 2
    db_session.expire_all()
    assert db_session.get(Contact, one.id).owner_id == colleague.id
    assert db_session.get(Contact, two.id).owner_id == colleague.id


async def test_a_selection_with_a_stranger_in_it_changes_nothing(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """All or nothing: the caller learns nothing about which ids are real."""
    mine = _contact(db_session, workspace.id, test_user.id, "Asha")
    theirs = _contact(db_session, workspace.id + 1, test_user.id, "Not ours")

    res = await client.post(
        "/v1/api/contacts/bulk-assign",
        json={"contact_ids": [mine.id, theirs.id], "owner_id": test_user.id},
        headers=auth_headers,
    )

    assert res.status_code == 404, res.text
    assert res.json()["detail"] == "Contact not found"
    db_session.expire_all()
    assert db_session.get(Contact, theirs.id).owner_id == test_user.id, "a stranger's row moved"


async def test_a_selection_can_be_given_one_label(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """The label is created once, not once per customer."""
    one = _contact(db_session, workspace.id, test_user.id, "Asha")
    two = _contact(db_session, workspace.id, test_user.id, "Bala")

    res = await client.post(
        "/v1/api/contacts/bulk-tag",
        json={"contact_ids": [one.id, two.id], "name": "trade fair"},
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    assert res.json()["affected"] == 2
    assert db_session.query(Tag).filter(Tag.tenant_id == workspace.id).count() == 1
    assert db_session.query(TagLink).filter(TagLink.tenant_id == workspace.id).count() == 2


async def test_a_delete_is_refused_when_one_customer_has_a_deal(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """Nothing is deleted, and the refusal names the customer who blocks it."""
    plain = _contact(db_session, workspace.id, test_user.id, "Asha")
    with_deal = _contact(db_session, workspace.id, test_user.id, "Bala")
    db_session.add(
        Deal(
            tenant_id=workspace.id,
            contact_id=with_deal.id,
            value_cents=50000,
            stage_id=stage_id_for(db_session, workspace.id, "qualified"),
        )
    )
    db_session.commit()

    res = await client.post(
        "/v1/api/contacts/bulk-delete",
        json={"contact_ids": [plain.id, with_deal.id]},
        headers=confirmed(auth_headers),
    )

    assert res.status_code == 400, res.text
    assert "Bala" in res.json()["detail"]
    assert "deal" in res.json()["detail"]
    db_session.expire_all()
    assert db_session.get(Contact, plain.id) is not None, "half the selection was deleted"
    assert db_session.get(Contact, with_deal.id) is not None


async def test_a_delete_takes_the_selection_and_keeps_the_records_behind_them(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """A lead is detached and an invoice keeps the name it was issued under."""
    one = _contact(db_session, workspace.id, test_user.id, "Asha")
    two = _contact(db_session, workspace.id, test_user.id, "Bala")
    lead = Lead(tenant_id=workspace.id, name="Asha lead", contact_id=one.id, owner_id=test_user.id)
    invoice = Invoice(
        tenant_id=workspace.id,
        contact_id=two.id,
        total_amount=1000,
        currency="INR",
        status="draft",
    )
    db_session.add_all([lead, invoice])
    db_session.commit()
    db_session.refresh(lead)
    db_session.refresh(invoice)

    res = await client.post(
        "/v1/api/contacts/bulk-delete",
        json={"contact_ids": [one.id, two.id]},
        headers=confirmed(auth_headers),
    )

    assert res.status_code == 200, res.text
    assert res.json()["affected"] == 2
    db_session.expire_all()
    assert db_session.get(Contact, one.id) is None
    assert db_session.get(Lead, lead.id).contact_id is None, "the lead still points at nobody"
    assert db_session.get(Invoice, invoice.id).recipient_name == "Bala"


async def test_a_delete_of_a_selection_asks_for_the_password(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """One request can remove a whole list, so the caller proves it is them."""
    one = _contact(db_session, workspace.id, test_user.id, "Asha")

    res = await client.post(
        "/v1/api/contacts/bulk-delete",
        json={"contact_ids": [one.id]},
        headers=auth_headers,
    )

    assert res.status_code in (401, 403), res.text
    db_session.expire_all()
    assert db_session.get(Contact, one.id) is not None


async def test_an_empty_selection_is_refused_rather_than_doing_nothing_quietly(
    client: AsyncClient, auth_headers, workspace
):
    res = await client.post(
        "/v1/api/contacts/bulk-assign",
        json={"contact_ids": [], "owner_id": 1},
        headers=auth_headers,
    )

    assert res.status_code == 400, res.text
    assert "Pick at least one customer" in res.json()["detail"]
