# tests/integration/test_a_workspace_names_its_stages.py
"""
A business's process is its own, so the board is the business's to name.

These tests are about the part that only rows make possible: rename a stage and
every deal in it follows, because a deal points at the row and not at the word.
Before this, "qualified" was a string on the deal and a CHECK constraint in the
database, and a business that calls that step "Site visit" could not use the board.
"""

import pytest

from app.models.crm import Deal, Lead
from tests.stages import stage_id_for

pytestmark = pytest.mark.asyncio


async def _lead(client, headers, name="Meera Textiles"):
    res = await client.post(
        "/v1/api/leads/", json={"name": name, "phone": "+919831000099"}, headers=headers
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


async def test_the_board_is_this_workspaces_own_six(client, auth_headers):
    res = await client.get("/v1/api/stages", headers=auth_headers)
    assert res.status_code == 200, res.text
    names = [row["name"] for row in res.json()]
    assert names == ["new", "qualified", "proposal", "negotiation", "won", "lost"], names


async def test_a_renamed_stage_keeps_its_deals(client, auth_headers, db_session, test_user):
    """The reason the stages are rows: a rename is a rename, not a migration."""
    lead_id = await _lead(client, auth_headers)
    deal = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead_id, "value_cents": 500000, "stage": "qualified"},
        headers=auth_headers,
    )
    assert deal.status_code == 201, deal.text
    deal_id = deal.json()["id"]
    qualified = stage_id_for(db_session, test_user.tenant_id, "qualified")

    renamed = await client.patch(
        f"/v1/api/stages/{qualified}", json={"name": "Site visit"}, headers=auth_headers
    )
    assert renamed.status_code == 200, renamed.text

    db_session.expire_all()
    row = db_session.query(Deal).filter(Deal.id == deal_id).one()
    assert row.stage_id == qualified, "the deal still points at the same stage"
    assert row.stage == "Site visit", "and the stage is now called what the workspace calls it"


async def test_a_deal_can_move_into_a_stage_the_workspace_invented(
    client, auth_headers, db_session, test_user
):
    made = await client.post(
        "/v1/api/stages",
        json={"name": "Awaiting PO", "probability": 80},
        headers=auth_headers,
    )
    assert made.status_code == 201, made.text
    new_stage = made.json()

    lead_id = await _lead(client, auth_headers)
    deal = await client.post(
        "/v1/api/deals/", json={"lead_id": lead_id, "value_cents": 1000}, headers=auth_headers
    )
    deal_id = deal.json()["id"]

    moved = await client.patch(
        f"/v1/api/deals/{deal_id}", json={"stage_id": new_stage["id"]}, headers=auth_headers
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["stage"] == "Awaiting PO"
    # A move does not rewrite the number: the stage suggests when a deal is created,
    # and after that the stored number is the number every screen reads.
    assert moved.json()["probability"] == 10, moved.json()

    # A deal created straight into the invented stage takes its suggestion.
    second = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead_id, "value_cents": 2000, "stage": "Awaiting PO"},
        headers=auth_headers,
    )
    assert second.status_code == 201, second.text
    assert second.json()["probability"] == 80, second.text


async def test_a_stage_holding_deals_cannot_be_removed(client, auth_headers, db_session, test_user):
    """Moving those deals is a decision about those deals, so it is not made quietly."""
    lead_id = await _lead(client, auth_headers)
    created = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead_id, "value_cents": 1000, "stage": "proposal"},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    proposal = stage_id_for(db_session, test_user.tenant_id, "proposal")

    res = await client.delete(f"/v1/api/stages/{proposal}", headers=auth_headers)
    assert res.status_code == 409, res.text
    message = res.json()["error"]["message"]
    assert "1 deal" in message, message
    assert "proposal" in message, message


async def test_an_empty_stage_can_be_removed(client, auth_headers):
    made = await client.post("/v1/api/stages", json={"name": "Parked"}, headers=auth_headers)
    stage = made.json()
    res = await client.delete(f"/v1/api/stages/{stage['id']}", headers=auth_headers)
    assert res.status_code == 204, res.text
    left = await client.get("/v1/api/stages", headers=auth_headers)
    assert "Parked" not in [row["name"] for row in left.json()]


async def test_a_viewer_cannot_rename_a_stage(client, headers_for, make_workspace_user, db_session):
    """A rename changes what every report says, so it is an admin's decision."""
    from app.models.auth import User
    from app.authentication.hashing import hash_password

    admin = make_workspace_user()
    viewer = User(
        tenant_id=admin.tenant_id,
        email=f"viewer-{admin.id}@example.com",
        hashed_password=hash_password("ViewerPass123!"),
        name="Viewer",
    )
    db_session.add(viewer)
    db_session.commit()
    db_session.refresh(viewer)

    qualified = stage_id_for(db_session, admin.tenant_id, "qualified")
    res = await client.patch(
        f"/v1/api/stages/{qualified}", json={"name": "Nope"}, headers=headers_for(viewer)
    )
    assert res.status_code in (403, 401), res.text
