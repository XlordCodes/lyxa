# tests/integration/test_a_deal_carries_its_own_notes.py
"""
A note about a deal, and a file that came with it.

The class this closes: a record a rep can fill in except for the part that is not
a field. A deal had a value, a stage and (since #406) a close date, a chance and a
reason it was lost - and nowhere to write "called him, he wants it after Diwali",
and nowhere to keep the quote PDF that the call was about.

What has to hold, and is checked here rather than assumed:

- a note written on a deal belongs to that deal, and is also on the customer
  behind it, because the customer is who a note is about;
- whose customer that is comes from deal_identity, so a deal that came from a
  lead and a deal opened straight against a customer behave the same;
- a note survives the deal's lead being deleted, because the deal keeps the
  customer the lead named (the #406 rule) and the note follows the customer;
- a viewer reads notes and files and cannot write either;
- another workspace can neither read nor download this deal's notes and files,
  and a file that exists in the workspace but hangs off another deal is not this
  deal's to hand out;
- the second copy of a stage's number is gone: the weighted forecast multiplies
  out the stored probability, so a deal the rep set by hand is not re-weighted
  behind their back.
"""

import io
import uuid

import pytest
from httpx import AsyncClient

from tests.conftest import confirmed

from app.models.crm import Contact, Deal, Lead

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


def _contact(db, user, name="Asha Rao"):
    contact = Contact(
        tenant_id=user.tenant_id,
        name=name,
        phone=f"+9194{uuid.uuid4().int % 100000000:08d}",
        owner_id=user.id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def _deal(client, user, headers_for, **payload):
    res = await client.post("/v1/api/deals/", json=payload, headers=headers_for(user))
    assert res.status_code == 201, res.text
    return res.json()


# A one-pixel PNG. Small, real, and a type the store accepts.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000a49444154789c6300010000050001"
    "0d0a2db40000000049454e44ae426082"
)


async def test_a_note_written_on_a_deal_is_on_the_deal_and_on_its_customer(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """The note is about this deal, and it is also about this customer."""
    user = make_workspace_user()
    contact = _contact(db_session, user)
    contact_id = contact.id
    deal = await _deal(
        client, user, headers_for, contact_id=contact_id, value_cents=250000, stage="qualified"
    )

    res = await client.post(
        f"/v1/api/deals/{deal['id']}/notes",
        json={"body": "Called him: wants it after Diwali."},
        headers=headers_for(user),
    )
    assert res.status_code == 201, res.text
    note = res.json()
    assert note["body"] == "Called him: wants it after Diwali."

    listed = await client.get(f"/v1/api/deals/{deal['id']}/notes", headers=headers_for(user))
    assert listed.status_code == 200, listed.text
    assert [row["body"] for row in listed.json()] == [note["body"]]

    # On the customer too, because that is who the note is about. Read from the
    # database rather than a route: the point is where the row points, not what a
    # screen chose to show.
    from app.models.activity import Activity

    row = (
        db_session.query(Activity)
        .filter(Activity.tenant_id == user.tenant_id, Activity.deal_id == deal["id"])
        .one()
    )
    assert row.channel == "note"
    assert row.contact_id == contact_id
    assert row.lead_id is None


async def test_a_note_on_a_deal_that_came_from_a_lead_names_the_leads_customer(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """The other half of the same rule: whose customer comes from the resolver."""
    user = make_workspace_user()
    contact = _contact(db_session, user)
    contact_id = contact.id
    lead = _lead(db_session, user, contact_id=contact_id)
    deal = await _deal(client, user, headers_for, lead_id=lead.id, value_cents=100000)

    res = await client.post(
        f"/v1/api/deals/{deal['id']}/notes",
        json={"body": "He asked for the quote in writing."},
        headers=headers_for(user),
    )
    assert res.status_code == 201, res.text

    from app.models.activity import Activity

    row = (
        db_session.query(Activity)
        .filter(Activity.tenant_id == user.tenant_id, Activity.deal_id == deal["id"])
        .one()
    )
    assert row.contact_id == contact_id, "the lead's customer is the note's customer"


async def test_a_note_survives_the_deal_losing_its_lead(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    Deleting the lead re-homes the deal and keeps the note.

    The #406 rule is that a deal keeps the customer the lead named; this is the
    same promise one table over - the note about that deal is not collateral.
    """
    user = make_workspace_user()
    contact = _contact(db_session, user)
    contact_id = contact.id
    lead = _lead(db_session, user, contact_id=contact_id)
    deal = await _deal(client, user, headers_for, lead_id=lead.id, value_cents=100000)
    await client.post(
        f"/v1/api/deals/{deal['id']}/notes",
        json={"body": "Second call went well."},
        headers=headers_for(user),
    )

    lead_id = lead.id
    # Leads are deleted in bulk and the caller proves it is them: one request can
    # remove a list, which is the shape a stolen session would use.
    res = await client.post(
        "/v1/api/leads/bulk-delete",
        json={"lead_ids": [lead_id]},
        headers=confirmed(headers_for(user)),
    )
    assert res.status_code == 200, res.text

    listed = await client.get(f"/v1/api/deals/{deal['id']}/notes", headers=headers_for(user))
    assert listed.status_code == 200, listed.text
    assert [row["body"] for row in listed.json()] == ["Second call went well."]

    db_session.expire_all()
    kept = db_session.query(Deal).filter(Deal.id == deal["id"]).one()
    assert kept.lead_id is None
    assert kept.contact_id == contact_id


async def test_an_empty_note_is_refused_with_a_sentence(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    contact = _contact(db_session, user)
    deal = await _deal(client, user, headers_for, contact_id=contact.id, value_cents=1000)

    res = await client.post(
        f"/v1/api/deals/{deal['id']}/notes", json={"body": "   "}, headers=headers_for(user)
    )
    assert res.status_code in (400, 422), res.text


async def test_a_viewer_reads_notes_and_cannot_write_one(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """Reading a pipeline is not editing one."""
    owner = make_workspace_user()
    contact = _contact(db_session, owner)
    deal = await _deal(client, owner, headers_for, contact_id=contact.id, value_cents=1000)
    await client.post(
        f"/v1/api/deals/{deal['id']}/notes", json={"body": "Left a voicemail."},
        headers=headers_for(owner),
    )

    viewer = make_workspace_user(tenant_id=owner.tenant_id, role="viewer")
    read = await client.get(f"/v1/api/deals/{deal['id']}/notes", headers=headers_for(viewer))
    assert read.status_code == 200, read.text
    assert len(read.json()) == 1

    write = await client.post(
        f"/v1/api/deals/{deal['id']}/notes", json={"body": "I should not be able to."},
        headers=headers_for(viewer),
    )
    assert write.status_code == 403, write.text


async def test_another_workspace_cannot_read_this_deals_notes(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()
    contact = _contact(db_session, owner)
    deal = await _deal(client, owner, headers_for, contact_id=contact.id, value_cents=1000)
    await client.post(
        f"/v1/api/deals/{deal['id']}/notes", json={"body": "Confidential pricing note."},
        headers=headers_for(owner),
    )

    stranger = make_workspace_user()
    res = await client.get(f"/v1/api/deals/{deal['id']}/notes", headers=headers_for(stranger))
    assert res.status_code == 404, res.text
    assert "Confidential pricing note." not in res.text


async def test_a_file_is_attached_to_a_deal_and_comes_back_down(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """Upload once through /files, link it to the deal, fetch it back."""
    user = make_workspace_user()
    contact = _contact(db_session, user)
    deal = await _deal(client, user, headers_for, contact_id=contact.id, value_cents=1000)

    upload = await client.post(
        "/v1/api/files",
        files={"file": ("quote.png", io.BytesIO(PNG), "image/png")},
        headers=headers_for(user),
    )
    assert upload.status_code == 201, upload.text
    file_id = upload.json()["id"]

    attached = await client.post(
        f"/v1/api/deals/{deal['id']}/attachments",
        json={"file_id": file_id},
        headers=headers_for(user),
    )
    assert attached.status_code == 201, attached.text
    assert attached.json()["file_id"] == file_id
    assert attached.json()["filename"] == "quote.png"

    listed = await client.get(
        f"/v1/api/deals/{deal['id']}/attachments", headers=headers_for(user)
    )
    assert listed.status_code == 200, listed.text
    assert [row["file_id"] for row in listed.json()] == [file_id]

    got = await client.get(
        f"/v1/api/deals/{deal['id']}/attachments/{file_id}", headers=headers_for(user)
    )
    assert got.status_code == 200, got.text
    # The store re-encodes images as it saves them, so the bytes are not the ones
    # that went up - what has to come back is the same picture, served as an
    # opaque download rather than as something a browser will render.
    assert got.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert got.headers["content-type"] == "application/octet-stream"
    assert got.headers["x-content-type-options"] == "nosniff"
    assert got.headers["content-security-policy"] == "sandbox"


async def test_the_same_file_twice_on_one_deal_is_one_link(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    user = make_workspace_user()
    contact = _contact(db_session, user)
    deal = await _deal(client, user, headers_for, contact_id=contact.id, value_cents=1000)
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("quote.png", io.BytesIO(PNG), "image/png")},
        headers=headers_for(user),
    )
    file_id = upload.json()["id"]

    for _ in range(2):
        res = await client.post(
            f"/v1/api/deals/{deal['id']}/attachments",
            json={"file_id": file_id},
            headers=headers_for(user),
        )
        assert res.status_code == 201, res.text

    listed = await client.get(
        f"/v1/api/deals/{deal['id']}/attachments", headers=headers_for(user)
    )
    assert len(listed.json()) == 1


async def test_a_file_on_another_deal_is_not_this_deals_to_hand_out(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The workspace owns the file; the deal owns the link.

    A file that exists in the workspace but hangs off another deal must not be
    downloadable through this deal's id, or the deal scoping means nothing.
    """
    user = make_workspace_user()
    contact = _contact(db_session, user)
    first = await _deal(client, user, headers_for, contact_id=contact.id, value_cents=1000)
    second = await _deal(client, user, headers_for, contact_id=contact.id, value_cents=2000)
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("quote.png", io.BytesIO(PNG), "image/png")},
        headers=headers_for(user),
    )
    file_id = upload.json()["id"]
    await client.post(
        f"/v1/api/deals/{first['id']}/attachments",
        json={"file_id": file_id},
        headers=headers_for(user),
    )

    res = await client.get(
        f"/v1/api/deals/{second['id']}/attachments/{file_id}", headers=headers_for(user)
    )
    assert res.status_code == 404, res.text


async def test_another_workspace_cannot_download_this_deals_file(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()
    contact = _contact(db_session, owner)
    deal = await _deal(client, owner, headers_for, contact_id=contact.id, value_cents=1000)
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("quote.png", io.BytesIO(PNG), "image/png")},
        headers=headers_for(owner),
    )
    file_id = upload.json()["id"]
    await client.post(
        f"/v1/api/deals/{deal['id']}/attachments",
        json={"file_id": file_id},
        headers=headers_for(owner),
    )

    stranger = make_workspace_user()
    res = await client.get(
        f"/v1/api/deals/{deal['id']}/attachments/{file_id}", headers=headers_for(stranger)
    )
    assert res.status_code == 404, res.text


async def test_the_weighted_forecast_reads_the_stored_probability(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The class: one deal, one probability, wherever it is read.

    A deal set to 60% on a stage whose suggestion is 30 must be weighted at 60.
    Before this, app/reports/service_report.py carried its own copy of the stage
    table and multiplied that out instead, so the report and the deal screen gave
    the same deal two different numbers.
    """
    user = make_workspace_user()
    contact = _contact(db_session, user)
    await _deal(
        client, user, headers_for,
        contact_id=contact.id,
        value_cents=100000,          # 1000.00
        stage="qualified",           # the stage suggests 30
        probability=60,              # the rep said 60, so 60 it is
    )

    res = await client.get("/v1/api/analytics/sales-summary", headers=headers_for(user))
    assert res.status_code == 200, res.text
    body = res.json()
    qualified = next(row for row in body["pipeline"] if row["stage"] == "qualified")
    assert qualified["value_cents"] == 100000
    assert qualified["weighted_cents"] == 60000, (
        "600.00 is 60% of 1000.00; 300.00 would be the stage's suggestion, not the "
        "stored number"
    )
