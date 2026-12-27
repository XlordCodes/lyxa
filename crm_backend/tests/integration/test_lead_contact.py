# tests/integration/test_lead_contact.py
"""
Module: Lead -> Contact link
Context: Pod B - CRM Domain.

A lead used to be a name typed twice: the same person could exist as a contact
and as a lead with nothing joining them. This slice adds `leads.contact_id`, a
nullable reference to a contact in the same workspace, set by hand in the lead
form. Nothing is inferred: a lead that was never linked stays unlinked and the
screen says so, because matching on email or phone at read time merges two
people the first time two people share a number.

What these tests pin down:
- a lead created with a contact keeps it, and comes back naming the contact
- a contact from another workspace is refused, with a message that names the id
- the link can be set and cleared by update
- a deal names the contact through its lead (the deal has no contact of its own)
- deleting a contact clears the leads pointing at it instead of failing
"""

import uuid
from datetime import timedelta

import pytest
from tests.conftest import confirmed
from tests.stages import stage_id_for
from httpx import AsyncClient
from sqlalchemy import text

from app.authentication.router import create_access_token

pytestmark = pytest.mark.asyncio


def _phone() -> str:
    """A phone number no other test in this database has used."""
    return "+9198" + f"{uuid.uuid4().int % 10**8:08d}"


async def _make_contact(client: AsyncClient, auth_headers, name: str = None) -> dict:
    res = await client.post(
        "/v1/api/contacts",
        json={
            "name": name or f"Contact {uuid.uuid4().hex[:6]}",
            "email": f"c_{uuid.uuid4().hex[:6]}@example.com",
            "phone": _phone(),
        },
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text
    return res.json()


async def _make_lead(client: AsyncClient, auth_headers, **extra) -> dict:
    res = await client.post(
        "/v1/api/leads/",
        json={
            "name": f"Lead {uuid.uuid4().hex[:6]}",
            "email": f"l_{uuid.uuid4().hex[:6]}@example.com",
            **extra,
        },
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text
    return res.json()


# =============================================================================
# The link itself
# =============================================================================


async def test_lead_created_with_a_contact_keeps_it(
    client: AsyncClient, auth_headers, db_session
):
    """The contact id is stored, not just echoed back in the response."""
    contact = await _make_contact(client, auth_headers, name="Ravi Kumar")

    lead = await _make_lead(client, auth_headers, contact_id=contact["id"])

    assert lead["contact_id"] == contact["id"]
    assert lead["contact_name"] == "Ravi Kumar"

    # Read it back from the database: the response could say anything.
    row = db_session.execute(
        text("SELECT contact_id FROM leads WHERE id = :id"), {"id": lead["id"]}
    ).scalar()
    assert row == contact["id"], "contact_id was not written to the lead row"

    # And the list endpoint names it too, which is what the screen reads.
    listed = await client.get("/v1/api/leads/", headers=auth_headers)
    assert listed.status_code == 200
    match = [item for item in listed.json() if item["id"] == lead["id"]]
    assert match and match[0]["contact_name"] == "Ravi Kumar"


async def test_lead_without_a_contact_says_nothing_rather_than_guessing(
    client: AsyncClient, auth_headers
):
    """
    A contact with the same email exists, and the lead is still not linked.

    This is the rule the slice was built on: no matching at read time. The lead
    comes back with a null contact, and the screen renders that as "No contact
    linked" rather than a blank or a guess.
    """
    email = f"same_{uuid.uuid4().hex[:6]}@example.com"
    await client.post(
        "/v1/api/contacts",
        json={"name": "Shared Email", "email": email, "phone": _phone()},
        headers=auth_headers,
    )
    lead = await _make_lead(client, auth_headers, email=email)

    assert lead["contact_id"] is None
    assert lead["contact_name"] is None


async def test_lead_phone_survives_creation(client: AsyncClient, auth_headers):
    """The phone on a new lead used to be validated and then dropped."""
    phone = _phone()
    lead = await _make_lead(client, auth_headers, phone=phone)
    assert lead["phone"] == phone


# =============================================================================
# Setting and clearing the link
# =============================================================================


async def test_lead_contact_can_be_linked_and_unlinked(
    client: AsyncClient, auth_headers, db_session
):
    contact = await _make_contact(client, auth_headers, name="Meera S")
    lead = await _make_lead(client, auth_headers)

    linked = await client.patch(
        f"/v1/api/leads/{lead['id']}",
        json={"contact_id": contact["id"]},
        headers=auth_headers,
    )
    assert linked.status_code == 200, linked.text
    assert linked.json()["contact_name"] == "Meera S"

    cleared = await client.patch(
        f"/v1/api/leads/{lead['id']}",
        json={"contact_id": None},
        headers=auth_headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["contact_id"] is None

    row = db_session.execute(
        text("SELECT contact_id FROM leads WHERE id = :id"), {"id": lead["id"]}
    ).scalar()
    assert row is None, "clearing the contact did not reach the row"


# =============================================================================
# Another workspace's contact is refused
# =============================================================================


async def test_contact_from_another_workspace_is_refused_on_create(
    client: AsyncClient, auth_headers, db_session, make_workspace_user
):
    """A contact id from workspace B cannot be attached to workspace A's lead."""
    from app.models.crm import Contact

    other = make_workspace_user(name="Other Workspace")
    foreign = Contact(
        tenant_id=other.tenant_id,
        name="Not Yours",
        email=f"x_{uuid.uuid4().hex[:6]}@example.com",
        phone=_phone(),
        owner_id=other.id,
    )
    db_session.add(foreign)
    db_session.commit()
    db_session.refresh(foreign)

    before = db_session.execute(text("SELECT count(*) FROM leads")).scalar()

    res = await client.post(
        "/v1/api/leads/",
        json={
            "name": "Cross Tenant",
            "email": f"ct_{uuid.uuid4().hex[:6]}@example.com",
            "contact_id": foreign.id,
        },
        headers=auth_headers,
    )
    assert res.status_code == 400, res.text
    assert str(foreign.id) in res.json()["detail"], "the error does not say which id"

    after = db_session.execute(text("SELECT count(*) FROM leads")).scalar()
    assert after == before, "a refused lead was still written"


async def test_contact_from_another_workspace_is_refused_on_update(
    client: AsyncClient, auth_headers, db_session, make_workspace_user
):
    from app.models.crm import Contact

    other = make_workspace_user(name="Other Workspace")
    foreign = Contact(
        tenant_id=other.tenant_id,
        name="Not Yours Either",
        email=f"y_{uuid.uuid4().hex[:6]}@example.com",
        phone=_phone(),
        owner_id=other.id,
    )
    db_session.add(foreign)
    db_session.commit()
    db_session.refresh(foreign)

    lead = await _make_lead(client, auth_headers)
    res = await client.patch(
        f"/v1/api/leads/{lead['id']}",
        json={"contact_id": foreign.id},
        headers=auth_headers,
    )
    assert res.status_code == 400, res.text

    row = db_session.execute(
        text("SELECT contact_id FROM leads WHERE id = :id"), {"id": lead["id"]}
    ).scalar()
    assert row is None, "a refused update still changed the row"


# =============================================================================
# The deal names the contact through its lead
# =============================================================================


async def test_deal_names_the_contact_through_its_lead(client: AsyncClient, auth_headers):
    """
    The deal has no contact of its own. It reads the lead's.

    Converting carries the contact over by construction: the deal points at the
    lead, and the lead is what knows the customer.
    """
    contact = await _make_contact(client, auth_headers, name="Anand R")
    lead = await _make_lead(client, auth_headers, contact_id=contact["id"])

    converted = await client.post(
        f"/v1/api/leads/{lead['id']}/convert",
        params={"value_cents": 250000},
        headers=auth_headers,
    )
    assert converted.status_code == 200, converted.text
    deal_id = converted.json()["id"]
    assert converted.json()["contact_name"] == "Anand R"

    listed = await client.get("/v1/api/deals/", headers=auth_headers)
    assert listed.status_code == 200
    match = [d for d in listed.json() if d["id"] == deal_id]
    assert match, "converted deal missing from the list"
    assert match[0]["contact_id"] == contact["id"]
    assert match[0]["contact_name"] == "Anand R"


async def test_deal_from_an_unlinked_lead_has_no_contact(client: AsyncClient, auth_headers):
    lead = await _make_lead(client, auth_headers)
    converted = await client.post(
        f"/v1/api/leads/{lead['id']}/convert",
        params={"value_cents": 1000},
        headers=auth_headers,
    )
    assert converted.status_code == 200, converted.text
    assert converted.json()["contact_name"] is None


# =============================================================================
# Deleting a contact that leads point at
# =============================================================================


async def test_deleting_a_contact_unlinks_its_leads(client: AsyncClient, auth_headers, db_session):
    """
    The reference is NO ACTION, so the delete has to clear the links itself.

    Before this, deleting a linked contact either failed on the foreign key or
    left a lead pointing at a contact that no longer exists.
    """
    contact = await _make_contact(client, auth_headers, name="Leaving Soon")
    lead = await _make_lead(client, auth_headers, contact_id=contact["id"])

    res = await client.delete(f"/v1/api/contacts/{contact['id']}", headers=confirmed(auth_headers))
    assert res.status_code == 200, res.text

    row = db_session.execute(
        text("SELECT contact_id FROM leads WHERE id = :id"), {"id": lead["id"]}
    ).scalar()
    assert row is None, "the lead still points at a deleted contact"

    # The lead itself is untouched: it lost its link, not its record.
    fetched = await client.get(f"/v1/api/leads/{lead['id']}", headers=auth_headers)
    assert fetched.status_code == 200
    assert fetched.json()["name"] == lead["name"]


# =============================================================================
# Narrowing the deals list to one lead or one contact
# =============================================================================


async def test_deals_can_be_narrowed_to_one_lead(client: AsyncClient, auth_headers):
    """
    The screen asks the server for one lead's deals instead of filtering a page.

    A page answer to a workspace question is right until the day the lead's deal
    is on page two and the section silently disappears.
    """
    contact = await _make_contact(client, auth_headers, name="Scoped Contact")
    lead = await _make_lead(client, auth_headers, contact_id=contact["id"])
    other = await _make_lead(client, auth_headers)

    mine = await client.post(
        f"/v1/api/leads/{lead['id']}/convert", params={"value_cents": 4200}, headers=auth_headers
    )
    assert mine.status_code == 200, mine.text
    theirs = await client.post(
        f"/v1/api/leads/{other['id']}/convert", params={"value_cents": 9900}, headers=auth_headers
    )
    assert theirs.status_code == 200, theirs.text

    res = await client.get(f"/v1/api/deals/?lead_id={lead['id']}", headers=auth_headers)
    assert res.status_code == 200, res.text
    ids = [deal["id"] for deal in res.json()]
    assert ids == [mine.json()["id"]], f"lead_id returned {ids}"

    by_contact = await client.get(f"/v1/api/deals/?contact_id={contact['id']}", headers=auth_headers)
    assert by_contact.status_code == 200, by_contact.text
    contact_ids = [deal["id"] for deal in by_contact.json()]
    assert contact_ids == [mine.json()["id"]], f"contact_id returned {contact_ids}"


async def test_deals_narrowed_by_another_workspaces_id_return_nothing(
    client: AsyncClient, auth_headers, db_session, make_workspace_user
):
    """
    A foreign id narrows to nothing. It is not a 500 and not somebody else's deals.
    """
    from app.models.crm import Contact, Deal, Lead

    other = make_workspace_user(name="Other Workspace")
    foreign_contact = Contact(
        tenant_id=other.tenant_id,
        name="Theirs",
        email=f"f_{uuid.uuid4().hex[:6]}@example.com",
        phone=_phone(),
        owner_id=other.id,
    )
    db_session.add(foreign_contact)
    db_session.commit()
    db_session.refresh(foreign_contact)

    foreign_lead = Lead(
        tenant_id=other.tenant_id, name="Their Lead", owner_id=other.id,
        contact_id=foreign_contact.id,
    )
    db_session.add(foreign_lead)
    db_session.commit()
    db_session.refresh(foreign_lead)

    db_session.add(
        Deal(
            tenant_id=other.tenant_id,
            lead_id=foreign_lead.id,
            value_cents=123456,
            stage_id=stage_id_for(db_session, other.tenant_id, "new"),
            seller_id=other.id,
        )
    )
    db_session.commit()

    by_lead = await client.get(f"/v1/api/deals/?lead_id={foreign_lead.id}", headers=auth_headers)
    assert by_lead.status_code == 200, by_lead.text
    assert by_lead.json() == [], "another workspace's lead id returned deals"

    by_contact = await client.get(
        f"/v1/api/deals/?contact_id={foreign_contact.id}", headers=auth_headers
    )
    assert by_contact.status_code == 200, by_contact.text
    assert by_contact.json() == [], "another workspace's contact id returned deals"
