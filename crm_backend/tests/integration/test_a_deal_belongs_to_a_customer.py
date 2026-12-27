# tests/integration/test_a_deal_belongs_to_a_customer.py
"""
A deal for a customer who has no lead, and the record a forecast needs.

The class this closes: a capability that exists in the API and nowhere a person
can reach it. POST /deals/ has been there and tested since before this, and no
screen called it, because the only way to open a deal was to convert a lead - so
a repeat order from an existing customer had nowhere to go.

What has to hold, and is checked here rather than assumed:

- a deal belongs to a lead or to a contact, never both and never neither;
- the customer it shows is one source, resolved in one place, so the list cannot
  disagree with the row;
- the probability is stored when the deal is created and is the number every
  screen reads - the stage suggests it once, and never overrides a rep;
- a lost deal says why, and a loss with no reason is refused rather than stored
  blank;
- deleting a lead does not delete its deals: they keep the customer the lead
  named, and a lead with deals and no customer is refused in words.
"""

import uuid
from datetime import date

import pytest
from httpx import AsyncClient

from tests.conftest import confirmed

from app.models.crm import Contact, Deal, Lead
from tests.stages import stage_id_for

pytestmark = pytest.mark.asyncio


def _lead(db, user, name="Asha Rao", contact_id=None):
    lead = Lead(
        tenant_id=user.tenant_id,
        name=name,
        status="new",
        owner_id=user.id,
        contact_id=contact_id,
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead


def _contact(db, user, name="Asha Rao", phone=None):
    contact = Contact(
        tenant_id=user.tenant_id,
        name=name,
        phone=phone or f"+9194{uuid.uuid4().int % 100000000:08d}",
        owner_id=user.id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def test_a_deal_can_be_opened_for_a_customer_with_no_lead(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """The repeat-order case: the customer exists, the lead never did."""
    user = make_workspace_user()
    contact = _contact(db_session, user)
    contact_id = contact.id

    res = await client.post(
        "/v1/api/deals/",
        json={"contact_id": contact_id, "value_cents": 250000, "stage": "qualified"},
        headers=headers_for(user),
    )

    assert res.status_code == 201, res.text
    body = res.json()
    assert body["lead_id"] is None
    assert body["contact_id"] == contact_id
    assert body["contact_name"] == "Asha Rao"
    assert body["value_cents"] == 250000

    row = db_session.query(Deal).filter(Deal.id == body["id"]).one()
    assert row.lead_id is None and row.contact_id == contact_id


async def test_a_deal_that_names_a_lead_and_a_customer_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    Two links can disagree about who the customer is, and this is the row every
    other one hangs off. Refused at the door rather than stored and reconciled.
    """
    user = make_workspace_user()
    lead = _lead(db_session, user)
    contact = _contact(db_session, user)
    lead_id, contact_id = lead.id, contact.id

    res = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead_id, "contact_id": contact_id, "value_cents": 100},
        headers=headers_for(user),
    )
    assert res.status_code == 422, res.text

    nothing = await client.post(
        "/v1/api/deals/", json={"value_cents": 100}, headers=headers_for(user)
    )
    assert nothing.status_code == 422, nothing.text
    assert db_session.query(Deal).filter(Deal.tenant_id == user.tenant_id).count() == 0


async def test_the_probability_is_stored_once_and_the_rep_can_overrule_the_stage(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    One number for one deal. The stage suggests it at creation; after that the
    stored value is what every screen and the forecast read, and a stage move
    does not quietly re-weight it.
    """
    user = make_workspace_user()
    contact = _contact(db_session, user)
    contact_id = contact.id

    suggested = await client.post(
        "/v1/api/deals/",
        json={"contact_id": contact_id, "value_cents": 100, "stage": "qualified"},
        headers=headers_for(user),
    )
    assert suggested.status_code == 201, suggested.text
    assert suggested.json()["probability"] == 30, suggested.json()

    by_hand = await client.post(
        "/v1/api/deals/",
        json={"contact_id": contact_id, "value_cents": 100, "stage": "qualified", "probability": 80},
        headers=headers_for(user),
    )
    assert by_hand.status_code == 201, by_hand.text
    assert by_hand.json()["probability"] == 80

    # Moving the stage leaves the stored number alone.
    moved = await client.patch(
        f"/v1/api/deals/{by_hand.json()['id']}",
        json={"stage": "negotiation"},
        headers=headers_for(user),
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["probability"] == 80, "the stage rewrote a number a rep had set"


async def test_a_deal_carries_the_date_it_is_expected_to_close(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    contact = _contact(db_session, user)

    res = await client.post(
        "/v1/api/deals/",
        json={
            "contact_id": contact.id,
            "value_cents": 100,
            "expected_close_date": "2027-01-31",
        },
        headers=headers_for(user),
    )
    assert res.status_code == 201, res.text
    assert res.json()["expected_close_date"] == "2027-01-31"
    row = db_session.query(Deal).filter(Deal.id == res.json()["id"]).one()
    assert row.expected_close_date == date(2027, 1, 31)


async def test_a_lost_deal_has_to_say_why(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    "Lost" with no reason is a row nobody can learn anything from, and the
    close dialog is the only moment the rep knows the answer.
    """
    user = make_workspace_user()
    lead = _lead(db_session, user)
    deal = Deal(tenant_id=user.tenant_id, lead_id=lead.id, value_cents=5000, stage_id=stage_id_for(db_session, user.tenant_id, "new"))
    db_session.add(deal)
    db_session.commit()
    deal_id = deal.id

    blank = await client.post(
        f"/v1/api/deals/{deal_id}/close", json={"outcome": "lost"}, headers=headers_for(user)
    )
    assert blank.status_code == 422, blank.text

    said = await client.post(
        f"/v1/api/deals/{deal_id}/close",
        json={"outcome": "lost", "lost_reason": "Bought from a competitor"},
        headers=headers_for(user),
    )
    assert said.status_code == 200, said.text
    assert said.json()["lost_reason"] == "Bought from a competitor"
    db_session.expire_all()
    assert (
        db_session.query(Deal).filter(Deal.id == deal_id).one().lost_reason
        == "Bought from a competitor"
    )


async def test_deleting_a_lead_hands_its_deals_to_its_customer(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    A deal is a money record; a lead is where it came from. Deleting the lead
    must not delete the deal and must not leave it pointing at nothing.
    """
    user = make_workspace_user()
    contact = _contact(db_session, user)
    lead = _lead(db_session, user, contact_id=contact.id)
    lead_id, contact_id = lead.id, contact.id
    deal = Deal(tenant_id=user.tenant_id, lead_id=lead_id, value_cents=9000, stage_id=stage_id_for(db_session, user.tenant_id, "new"))
    db_session.add(deal)
    db_session.commit()
    deal_id = deal.id

    res = await client.post(
        "/v1/api/leads/bulk-delete",
        json={"lead_ids": [lead_id]},
        headers=confirmed(headers_for(user)),
    )
    assert res.status_code == 200, res.text

    db_session.expire_all()
    assert db_session.query(Lead).filter(Lead.id == lead_id).count() == 0
    kept = db_session.query(Deal).filter(Deal.id == deal_id).one()
    assert kept.lead_id is None
    assert kept.contact_id == contact_id, "the deal lost its customer with the lead"


async def test_a_lead_with_deals_and_no_customer_cannot_be_deleted(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The other half of the same rule. Its deals would have nobody, so the answer
    is a sentence naming the lead, not a deletion that leaves a null behind.
    """
    user = make_workspace_user()
    lead = _lead(db_session, user, name="No Customer Lead")
    lead_id = lead.id
    db_session.add(Deal(tenant_id=user.tenant_id, lead_id=lead_id, value_cents=100, stage_id=stage_id_for(db_session, user.tenant_id, "new")))
    db_session.commit()

    res = await client.post(
        "/v1/api/leads/bulk-delete",
        json={"lead_ids": [lead_id]},
        headers=confirmed(headers_for(user)),
    )
    assert res.status_code in (400, 409), res.text
    assert "No Customer Lead" in res.text
    db_session.expire_all()
    assert db_session.query(Lead).filter(Lead.id == lead_id).count() == 1, "the lead was deleted anyway"


async def test_a_customer_with_deals_cannot_be_deleted_quietly(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The mirror of the lead case, and the one an SMB hits in its first week while
    cleaning up a duplicate customer. A deal that belongs to a customer has
    nowhere to go when the customer goes, and the foreign key would answer with
    a 500 nobody can act on. Refused in words, naming the count and the two ways
    forward.
    """
    user = make_workspace_user()
    contact = _contact(db_session, user, name="Duplicate Asha")
    contact_id = contact.id
    db_session.add(
        Deal(tenant_id=user.tenant_id, contact_id=contact_id, value_cents=7000, stage_id=stage_id_for(db_session, user.tenant_id, "new"))
    )
    db_session.commit()

    res = await client.delete(
        f"/v1/api/contacts/{contact_id}", headers=confirmed(headers_for(user))
    )

    assert res.status_code == 409, res.text
    assert "1 deal" in res.text, res.text
    assert "Point them at another customer" in res.text, res.text
    db_session.expire_all()
    assert db_session.query(Contact).filter(Contact.id == contact_id).count() == 1, (
        "the customer was deleted anyway"
    )
    assert db_session.query(Deal).filter(Deal.contact_id == contact_id).count() == 1


async def test_a_customer_with_no_deals_still_deletes(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """The guard must not become a wall: a customer with nothing on them goes."""
    user = make_workspace_user()
    contact = _contact(db_session, user, name="Nobody's Deal")
    contact_id = contact.id

    res = await client.delete(
        f"/v1/api/contacts/{contact_id}", headers=confirmed(headers_for(user))
    )

    assert res.status_code == 200, res.text
    db_session.expire_all()
    assert db_session.query(Contact).filter(Contact.id == contact_id).count() == 0
