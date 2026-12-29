# tests/integration/test_a_record_carries_a_label.py
"""
Tags: the cheapest way to group a list, and the rules that make one trustworthy.

A segment is a rule the server evaluates; a tag is a decision somebody made about
one record. Both are needed, and the second one had nowhere to live: every
grouping meant building a segment first, which is the long way round for "the
people I met at the trade fair".

What this file pins is what a label has to get right to be worth putting on
anything:

- **One name is one tag, whatever case it was typed in.** "Chennai" and "chennai"
  are the same label to the person reading the list, and two of them make the
  filter lie.
- **Attaching twice is the same fact.** A second link would show the label twice
  and make the count wrong.
- **A stranger's record is a 404 with the same words a made-up id gets.** The
  difference would tell a stranger which ids are real.
- **Deleting a label does not touch the records that carried it.** The label is
  not part of the record.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.models.crm import Contact, Deal
from app.models.tag import Tag, TagLink
from tests.stages import stage_id_for

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(test_workspace, db_session):
    tenant, _roles = test_workspace
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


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


def _deal(db_session, tenant_id: int, stage_id: int, contact_id: int):
    # A deal has to name somebody: ck_deals_has_an_owner refuses a row with no
    # lead, no contact and no seller.
    row = Deal(
        tenant_id=tenant_id, value_cents=100000, stage_id=stage_id, contact_id=contact_id
    )
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


async def test_a_tag_goes_on_a_contact_and_on_a_deal(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """The whole point, in one test: one label, two kinds of record, both read back."""
    contact = _contact(db_session, workspace.id, test_user.id)
    deal = _deal(
        db_session,
        workspace.id,
        stage_id_for(db_session, workspace.id, "qualified"),
        contact.id,
    )

    on_contact = await client.post(
        f"/v1/api/contacts/{contact.id}/tags",
        json={"name": "trade fair"},
        headers=auth_headers,
    )
    assert on_contact.status_code == 201, on_contact.text
    tag_id = on_contact.json()["id"]

    on_deal = await client.post(
        f"/v1/api/deals/{deal.id}/tags",
        json={"tag_id": tag_id},
        headers=auth_headers,
    )
    assert on_deal.status_code == 201, on_deal.text
    assert on_deal.json()["id"] == tag_id, "the same label on both records is one tag"

    contact_tags = await client.get(f"/v1/api/contacts/{contact.id}/tags", headers=auth_headers)
    deal_tags = await client.get(f"/v1/api/deals/{deal.id}/tags", headers=auth_headers)
    assert [tag["name"] for tag in contact_tags.json()] == ["trade fair"]
    assert [tag["name"] for tag in deal_tags.json()] == ["trade fair"]

    listing = await client.get("/v1/api/tags", headers=auth_headers)
    assert listing.status_code == 200
    counts = {row["name"]: row["count"] for row in listing.json()}
    assert counts["trade fair"] == 2, "the count is records carrying the label, not links"


async def test_one_name_is_one_tag_whatever_case_it_was_typed_in(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """
    "Chennai" and "chennai" are the same label to a person, so they are one row.

    Two tags a person cannot tell apart is a filter that quietly answers half the
    question.
    """
    first = _contact(db_session, workspace.id, test_user.id, "Asha")
    second = _contact(db_session, workspace.id, test_user.id, "Bala")

    a = await client.post(
        f"/v1/api/contacts/{first.id}/tags", json={"name": "Chennai"}, headers=auth_headers
    )
    b = await client.post(
        f"/v1/api/contacts/{second.id}/tags", json={"name": "chennai"}, headers=auth_headers
    )

    assert a.status_code == 201, a.text
    assert b.status_code == 201, b.text
    assert b.json()["id"] == a.json()["id"], "a second spelling made a second tag"
    assert db_session.query(Tag).filter(Tag.tenant_id == workspace.id).count() == 1
    # The spelling that was stored is the one somebody typed first, so the list
    # reads like their list rather than like the database's idea of it.
    assert a.json()["name"] == "Chennai"


async def test_attaching_the_same_label_twice_is_one_link(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """A second press means one label, not a duplicate row and a wrong count."""
    contact = _contact(db_session, workspace.id, test_user.id)

    first = await client.post(
        f"/v1/api/contacts/{contact.id}/tags", json={"name": "vip"}, headers=auth_headers
    )
    second = await client.post(
        f"/v1/api/contacts/{contact.id}/tags", json={"name": "VIP"}, headers=auth_headers
    )

    assert first.status_code == 201 and second.status_code == 201
    assert db_session.query(TagLink).filter(TagLink.tenant_id == workspace.id).count() == 1
    listing = await client.get("/v1/api/tags", headers=auth_headers)
    assert listing.json()[0]["count"] == 1


async def test_a_strangers_contact_is_not_found_and_nothing_is_written(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """The same 404 a made-up id gets: the difference would map the other workspace."""
    other = _contact(db_session, workspace.id + 1, test_user.id, "Not ours")

    res = await client.post(
        f"/v1/api/contacts/{other.id}/tags", json={"name": "sneaky"}, headers=auth_headers
    )

    assert res.status_code == 404, res.text
    assert res.json()["detail"] == "Record not found"
    assert db_session.query(TagLink).filter(TagLink.record_id == other.id).count() == 0


async def test_deleting_a_label_takes_it_off_every_record_and_keeps_the_records(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """A label is not part of the record it sits on."""
    contact = _contact(db_session, workspace.id, test_user.id)
    created = await client.post(
        f"/v1/api/contacts/{contact.id}/tags", json={"name": "old campaign"}, headers=auth_headers
    )
    tag_id = created.json()["id"]

    removed = await client.delete(f"/v1/api/tags/{tag_id}", headers=auth_headers)

    assert removed.status_code == 204, removed.text
    assert db_session.query(TagLink).filter(TagLink.tag_id == tag_id).count() == 0
    assert db_session.get(Contact, contact.id) is not None, "deleting a label deleted a customer"
    tags = await client.get(f"/v1/api/contacts/{contact.id}/tags", headers=auth_headers)
    assert tags.json() == []


async def test_a_label_needs_a_name_and_a_short_one(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """An empty chip cannot be read or filtered on, and neither can a paragraph."""
    contact = _contact(db_session, workspace.id, test_user.id)

    empty = await client.post(
        f"/v1/api/contacts/{contact.id}/tags", json={"name": "   "}, headers=auth_headers
    )
    long = await client.post(
        f"/v1/api/contacts/{contact.id}/tags", json={"name": "x" * 49}, headers=auth_headers
    )

    assert empty.status_code == 400, empty.text
    assert "needs a name" in empty.json()["detail"]
    assert long.status_code == 400, long.text
    assert "at most 48 characters" in long.json()["detail"]


async def test_creating_a_label_that_exists_answers_with_the_one_that_exists(
    client: AsyncClient, auth_headers, db_session, workspace
):
    """A second "chennai" is not an error to the person who typed it."""
    first = await client.post("/v1/api/tags", json={"name": "Chennai"}, headers=auth_headers)
    second = await client.post("/v1/api/tags", json={"name": "chennai"}, headers=auth_headers)

    assert first.status_code == 201, first.text
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"]


async def test_taking_a_label_off_one_record_leaves_the_others(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """Removing a chip from one customer is not removing the label from the workspace."""
    one = _contact(db_session, workspace.id, test_user.id, "Asha")
    two = _contact(db_session, workspace.id, test_user.id, "Bala")
    created = await client.post(
        f"/v1/api/contacts/{one.id}/tags", json={"name": "regular"}, headers=auth_headers
    )
    tag_id = created.json()["id"]
    await client.post(
        f"/v1/api/contacts/{two.id}/tags", json={"tag_id": tag_id}, headers=auth_headers
    )

    removed = await client.delete(
        f"/v1/api/contacts/{one.id}/tags/{tag_id}", headers=auth_headers
    )

    assert removed.status_code == 204, removed.text
    assert (await client.get(f"/v1/api/contacts/{one.id}/tags", headers=auth_headers)).json() == []
    remaining = await client.get(f"/v1/api/contacts/{two.id}/tags", headers=auth_headers)
    assert [tag["name"] for tag in remaining.json()] == ["regular"]


async def test_the_contacts_list_can_be_asked_for_one_label(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """
    The filter the labels are for: show me the ones I tagged, not the whole list.

    The count has to follow the filter too - a total of 40 beside a list of 3 is
    the kind of header that makes somebody distrust the screen.
    """
    tagged = _contact(db_session, workspace.id, test_user.id, "Tagged")
    _contact(db_session, workspace.id, test_user.id, "Not tagged")
    created = await client.post(
        f"/v1/api/contacts/{tagged.id}/tags", json={"name": "trade fair"}, headers=auth_headers
    )
    tag_id = created.json()["id"]

    filtered = await client.get(f"/v1/api/contacts?tag_id={tag_id}", headers=auth_headers)
    everything = await client.get("/v1/api/contacts", headers=auth_headers)

    assert filtered.status_code == 200, filtered.text
    assert [row["name"] for row in filtered.json()] == ["Tagged"]
    assert filtered.headers["x-total-count"] == "1", filtered.headers
    assert len(everything.json()) >= 2
    assert everything.headers["x-total-count"] != "1"


async def test_a_label_from_another_workspace_filters_nothing(
    client: AsyncClient, auth_headers, db_session, workspace, test_user
):
    """A stranger's label id is a list of nobody, not a list of everybody."""
    _contact(db_session, workspace.id, test_user.id, "Asha")

    res = await client.get("/v1/api/contacts?tag_id=99999999", headers=auth_headers)

    assert res.status_code == 200, res.text
    assert res.json() == []
    assert res.headers["x-total-count"] == "0"
