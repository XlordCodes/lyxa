# tests/integration/test_two_records_that_are_one_person.py
"""
Two rows that are one customer, becoming one customer.

The class: a record that stops being a record without the product noticing. The
product already refused to create a duplicate it saw at the door; it had nothing to
say about the ones already inside, and importing the same list twice is the
ordinary way they get there.

What has to be true afterwards: the pair is findable and says why, everything that
pointed at the loser points at the winner, the loser is a pointer rather than a
hole, and no list, count or segment still treats it as a live record.
"""

import uuid

import pytest

from app.models.company import Company
from app.models.crm import Contact, Deal, Lead
from app.models.finance import Invoice
from app.models.task import Task
from tests.stages import stage_id_for

pytestmark = pytest.mark.asyncio


def _contact(db, user, name, phone=None, email=None):
    row = Contact(
        tenant_id=user.tenant_id,
        name=name,
        phone=phone,
        email=email,
        owner_id=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


async def test_a_number_typed_two_ways_is_a_candidate_and_says_so(
    client, headers_for, db_session, make_workspace_user
):
    me = make_workspace_user()
    first = _contact(db_session, me, "Meera Textiles", phone="+919876543210")
    second = _contact(db_session, me, "Meera Textiles (old)", phone="098765 43210")

    res = await client.get("/v1/api/contacts/duplicates", headers=headers_for(me))
    assert res.status_code == 200, res.text
    pairs = res.json()
    ids = {frozenset((pair["keep"]["id"], pair["other"]["id"])) for pair in pairs}
    assert frozenset((first.id, second.id)) in ids, pairs
    pair = next(p for p in pairs if {p["keep"]["id"], p["other"]["id"]} == {first.id, second.id})
    assert any("phone" in reason for reason in pair["reasons"]), pair["reasons"]


async def test_every_reason_is_a_sentence_the_screen_can_print(
    client, headers_for, db_session, make_workspace_user
):
    """
    The class: a reason written for a developer and printed to a person.

    The pair's reason is the only thing on the duplicates screen that explains why
    two records are there, and the page prints it as it arrives. A fragment that
    starts lowercase, or a value left inside a parenthesis, reads as an unfinished
    line - and the fix belongs here, where the sentence is written, not in the page
    that happens to print it.
    """
    me = make_workspace_user()
    _contact(db_session, me, "Meera Textiles", phone="+919876543210", email="Meera@Textiles.in")
    _contact(db_session, me, "meera textiles", phone="098765 43210", email="meera@textiles.in")
    _contact(db_session, me, "Salem Print Works", phone="+919000000001")

    res = await client.get("/v1/api/contacts/duplicates", headers=headers_for(me))
    assert res.status_code == 200, res.text
    pairs = res.json()
    assert pairs, "no pair was reported for records that share a number and an address"
    reasons = [reason for pair in pairs for reason in pair["reasons"]]
    assert reasons
    for reason in reasons:
        assert reason[0].isupper(), f"a reason starts lowercase: {reason!r}"
        assert reason.endswith("."), f"a reason does not finish with a full stop: {reason!r}"
        assert reason.count("(") == reason.count(")"), f"a reason has an unclosed bracket: {reason!r}"


async def test_a_merge_moves_everything_that_pointed_at_the_loser(
    client, headers_for, db_session, make_workspace_user
):
    """
    The whole reason a merge exists: the history follows the person, not the row.

    The loser has a lead, a deal, an invoice and a task. All four have to end up on
    the winner, and the loser has to stop being a live record.
    """
    me = make_workspace_user()
    winner = _contact(db_session, me, "Meera Textiles", phone="+919876543210")
    loser = _contact(db_session, me, "Meera Textiles (old)", phone="098765 43210")

    lead = Lead(tenant_id=me.tenant_id, name="Meera", phone="098765 43210", contact_id=loser.id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)
    db_session.add(
        Deal(
            tenant_id=me.tenant_id,
            lead_id=lead.id,
            value_cents=500000,
            stage_id=stage_id_for(db_session, me.tenant_id, "new"),
        )
    )
    db_session.add(
        Invoice(
            tenant_id=me.tenant_id,
            contact_id=loser.id,
            total_amount=1000,
            currency="INR",
            status="issued",
        )
    )
    db_session.add(Task(tenant_id=me.tenant_id, contact_id=loser.id, title="Call back"))
    db_session.commit()

    res = await client.post(
        "/v1/api/contacts/merge",
        json={"keep_id": winner.id, "merge_id": loser.id},
        headers=headers_for(me),
    )
    assert res.status_code == 200, res.text
    moved = res.json()["moved"]
    assert moved.get("leads", 0) >= 1, moved
    assert moved.get("invoices", 0) >= 1, moved
    assert moved.get("tasks", 0) >= 1, moved

    db_session.expire_all()
    assert db_session.query(Lead).filter(Lead.id == lead.id).one().contact_id == winner.id
    assert db_session.query(Invoice).filter(Invoice.contact_id == winner.id).count() >= 1
    assert db_session.query(Task).filter(Task.contact_id == winner.id).count() >= 1
    loser_after = db_session.query(Contact).filter(Contact.id == loser.id).one()
    assert loser_after.deleted_at is not None, "the loser stops being a live record"
    assert loser_after.merged_into_id == winner.id, "and says what it became"


async def test_a_merged_contact_is_not_in_the_list_or_the_count(
    client, headers_for, db_session, make_workspace_user
):
    me = make_workspace_user()
    winner = _contact(db_session, me, "Gopal Traders", phone="+919811111111")
    loser = _contact(db_session, me, "Gopal Traders dup", phone="09811111111")

    before = await client.get("/v1/api/contacts", headers=headers_for(me))
    before_total = int(before.headers.get("x-total-count", "0"))

    res = await client.post(
        "/v1/api/contacts/merge",
        json={"keep_id": winner.id, "merge_id": loser.id},
        headers=headers_for(me),
    )
    assert res.status_code == 200, res.text

    after = await client.get("/v1/api/contacts", headers=headers_for(me))
    after_total = int(after.headers.get("x-total-count", "0"))
    assert after_total == before_total - 1, (before_total, after_total)
    names = [row["name"] for row in after.json()]
    assert "Gopal Traders dup" not in names, names


async def test_a_record_cannot_be_merged_into_itself(client, headers_for, db_session, make_workspace_user):
    me = make_workspace_user()
    row = _contact(db_session, me, "Solo", phone="+919822222222")
    res = await client.post(
        "/v1/api/contacts/merge",
        json={"keep_id": row.id, "merge_id": row.id},
        headers=headers_for(me),
    )
    assert res.status_code == 409, res.text


async def test_another_workspaces_contact_reads_as_not_found(
    client, headers_for, db_session, make_workspace_user
):
    """A stranger's id must not merge anything, and must not say whether it exists."""
    me = make_workspace_user()
    mine = _contact(db_session, me, "Mine", phone="+919833333333")

    them = make_workspace_user(name="Them")
    theirs = _contact(db_session, them, "Theirs", phone="+919844444444")

    res = await client.post(
        "/v1/api/contacts/merge",
        json={"keep_id": mine.id, "merge_id": theirs.id},
        headers=headers_for(me),
    )
    assert res.status_code == 404, res.text
    db_session.expire_all()
    assert db_session.query(Contact).filter(Contact.id == theirs.id).one().deleted_at is None


# --- the same question for a firm -------------------------------------------


def _company(db, user, name, domain=None):
    row = Company(tenant_id=user.tenant_id, name=name, domain=domain)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


async def test_two_companies_on_one_domain_are_a_candidate(
    client, headers_for, db_session, make_workspace_user
):
    me = make_workspace_user()
    first = _company(db_session, me, "Acme", domain="acme.example")
    second = _company(db_session, me, "Acme Pvt Ltd", domain="www.acme.example")

    res = await client.get("/v1/api/companies/duplicates", headers=headers_for(me))
    assert res.status_code == 200, res.text
    pairs = res.json()
    ids = {frozenset((pair["keep"]["id"], pair["other"]["id"])) for pair in pairs}
    assert frozenset((first.id, second.id)) in ids, pairs
    pair = next(p for p in pairs if {p["keep"]["id"], p["other"]["id"]} == {first.id, second.id})
    assert any("website" in reason for reason in pair["reasons"]), pair["reasons"]


async def test_merging_two_companies_moves_their_people_once(
    client, headers_for, db_session, make_workspace_user
):
    """A person at both firms is at the survivor once, not twice."""
    from app.models.company import ContactCompany

    me = make_workspace_user()
    keep = _company(db_session, me, "Acme", domain="acme.example")
    gone = _company(db_session, me, "Acme Pvt Ltd", domain="www.acme.example")
    person = _contact(db_session, me, "Priya", phone="+919855555555")
    other = _contact(db_session, me, "Arun", phone="+919866666666")

    db_session.add(ContactCompany(tenant_id=me.tenant_id, contact_id=person.id, company_id=keep.id))
    db_session.add(ContactCompany(tenant_id=me.tenant_id, contact_id=person.id, company_id=gone.id))
    db_session.add(ContactCompany(tenant_id=me.tenant_id, contact_id=other.id, company_id=gone.id))
    db_session.commit()

    res = await client.post(
        "/v1/api/companies/merge",
        json={"keep_id": keep.id, "merge_id": gone.id},
        headers=headers_for(me),
    )
    assert res.status_code == 200, res.text

    db_session.expire_all()
    at_keep = db_session.query(ContactCompany).filter(ContactCompany.company_id == keep.id).all()
    people = sorted(row.contact_id for row in at_keep)
    assert people == sorted([person.id, other.id]), people
    assert (
        db_session.query(ContactCompany).filter(ContactCompany.company_id == gone.id).count() == 0
    ), "nobody is left at the folded-in firm"
    gone_after = db_session.query(Company).filter(Company.id == gone.id).one()
    assert gone_after.merged_into_id == keep.id
    assert gone_after.deleted_at is not None


# --- an old link to a merged record ------------------------------------------


async def test_a_link_to_a_merged_contact_lands_on_the_survivor(
    client, headers_for, db_session, make_workspace_user
):
    """
    Somebody saved a link months ago. It should open the person who exists.

    The response carries the id that was asked for, so the screen can say "merged
    into this record" rather than quietly showing a different person.
    """
    me = make_workspace_user()
    winner = _contact(db_session, me, "Meera", phone="+919877777777")
    loser = _contact(db_session, me, "Meera (old)", phone="09877777777")

    merged = await client.post(
        "/v1/api/contacts/merge",
        json={"keep_id": winner.id, "merge_id": loser.id},
        headers=headers_for(me),
    )
    assert merged.status_code == 200, merged.text

    res = await client.get(f"/v1/api/contacts/{loser.id}", headers=headers_for(me))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["id"] == winner.id, "the link opens the person who exists"
    assert body["merged_from_id"] == loser.id, "and says which id was asked for"


async def test_a_chain_of_merges_is_followed_to_the_end(
    client, headers_for, db_session, make_workspace_user
):
    """The survivor of one merge can be the loser of a later one."""
    me = make_workspace_user()
    first = _contact(db_session, me, "A", phone="+919811112222")
    second = _contact(db_session, me, "B", phone="09811112222")
    third = _contact(db_session, me, "C", phone="+919833334444")

    for keep, gone in ((second.id, first.id), (third.id, second.id)):
        res = await client.post(
            "/v1/api/contacts/merge",
            json={"keep_id": keep, "merge_id": gone},
            headers=headers_for(me),
        )
        assert res.status_code == 200, res.text

    res = await client.get(f"/v1/api/contacts/{first.id}", headers=headers_for(me))
    assert res.status_code == 200, res.text
    assert res.json()["id"] == third.id, "two hops, to the record that exists"
    assert res.json()["merged_from_id"] == first.id


async def test_a_write_to_a_merged_contact_is_refused_naming_the_survivor(
    client, headers_for, db_session, make_workspace_user
):
    """
    A GET follows a merge. A write does not: landing on a record the client did not
    name is a surprise that changes somebody else's data.
    """
    me = make_workspace_user()
    winner = _contact(db_session, me, "Meera", phone="+919855556666")
    loser = _contact(db_session, me, "Meera (old)", phone="09855556666")
    merged = await client.post(
        "/v1/api/contacts/merge",
        json={"keep_id": winner.id, "merge_id": loser.id},
        headers=headers_for(me),
    )
    assert merged.status_code == 200, merged.text

    res = await client.put(
        f"/v1/api/contacts/{loser.id}",
        json={"name": "Somebody else"},
        headers=headers_for(me),
    )
    assert res.status_code == 409, res.text
    assert str(winner.id) in res.json()["error"]["message"], res.text


def test_a_merge_loop_stops_instead_of_spinning(db_session, make_workspace_user):
    """
    A cycle should never exist. If one does, a request path must answer rather than
    loop - a wrong answer beats a hung request.
    """
    from app.services import record_merge

    me = make_workspace_user()
    first = _contact(db_session, me, "Loop A", phone="+919800001111")
    second = _contact(db_session, me, "Loop B", phone="+919800002222")
    first.merged_into_id = second.id
    second.merged_into_id = first.id
    db_session.commit()

    row, asked, was_merged = record_merge.resolve_live(db_session, me.tenant_id, first.id)
    assert row is not None, "it answers instead of spinning"
    assert asked == first.id
    assert was_merged is True
