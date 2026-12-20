"""
Closing a deal is an action, not a stage edit that happens to end it.

Reopening was already its own route with its own row in the trail. Closing was
not: the board dropped a card into Won and PATCHed a field, so the trail said
"update" and the value the deal closed at could only be read by comparing two
rows. Two deals closed by the same person for the same amount looked like two
unrelated edits.

So closing has its own route and its own row, the row carries the value the deal
closed at, a second close is refused, and a stage edit that lands on won or lost
is refused with the sentence that says where to go instead.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text

pytestmark = pytest.mark.asyncio


async def _deal(committing_client, value_cents: int = 50000):
    client, session = committing_client
    from tests.integration.test_an_audit_row_survives_its_request import (
        _headers,
        _workspace_and_admin,
    )

    user = _workspace_and_admin(session, 9400)
    headers = await _headers(client, user)
    lead = await client.post(
        "/v1/api/leads/", json={"name": f"Closing {uuid.uuid4().hex[:6]}"}, headers=headers
    )
    assert lead.status_code in (200, 201), lead.text
    deal = await client.post(
        f"/v1/api/leads/{lead.json()['id']}/convert",
        params={"value_cents": value_cents},
        headers=headers,
    )
    assert deal.status_code == 200, deal.text
    return client, headers, deal.json()["id"], user


async def _close_rows(committing_client, deal_id: int):
    _, session = committing_client
    rows = session.execute(
        text(
            "SELECT action, changes, actor_email FROM audit_logs "
            "WHERE entity = 'Deal' AND entity_id = :id ORDER BY id"
        ),
        {"id": deal_id},
    ).mappings().all()
    return rows


async def test_closing_writes_its_own_row_with_the_value_it_closed_at(committing_client):
    client, headers, deal_id, user = await _deal(committing_client, 50000)

    closed = await client.post(
        f"/v1/api/deals/{deal_id}/close", json={"outcome": "won"}, headers=headers
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["stage"] == "won"

    rows = await _close_rows(committing_client, deal_id)
    actions = [row["action"] for row in rows]
    assert "close" in actions, f"closing wrote no row of its own: {actions}"
    row = next(row for row in rows if row["action"] == "close")
    assert row["changes"]["stage"] == {"old": "new", "new": "won"}, row["changes"]
    assert row["changes"]["value_cents"] == {"old": 50000, "new": 50000}, row["changes"]
    assert row["actor_email"] == user.email, row


async def test_closing_an_already_closed_deal_is_refused(committing_client):
    client, headers, deal_id, _ = await _deal(committing_client)
    # A lost close names why it was lost: the schema refuses a loss with no
    # reason, so the request carries one the way the dialog does.
    first = await client.post(
        f"/v1/api/deals/{deal_id}/close",
        json={"outcome": "lost", "lost_reason": "Bought from a competitor"},
        headers=headers,
    )
    assert first.status_code == 200, first.text

    second = await client.post(
        f"/v1/api/deals/{deal_id}/close", json={"outcome": "won"}, headers=headers
    )
    assert second.status_code == 409, second.text
    assert "already lost" in second.json()["error"]["message"], second.text


async def test_a_stage_edit_cannot_close_a_deal(committing_client):
    client, headers, deal_id, _ = await _deal(committing_client)

    patched = await client.patch(
        f"/v1/api/deals/{deal_id}", json={"stage": "won"}, headers=headers
    )
    assert patched.status_code == 409, patched.text
    assert "/close" in patched.json()["error"]["message"], patched.text

    rows = await _close_rows(committing_client, deal_id)
    assert "close" not in [row["action"] for row in rows], "a refused edit still closed it"


async def test_an_outcome_that_is_not_closed_is_refused(committing_client):
    client, headers, deal_id, _ = await _deal(committing_client)

    refused = await client.post(
        f"/v1/api/deals/{deal_id}/close", json={"outcome": "negotiation"}, headers=headers
    )
    assert refused.status_code == 422, refused.text


async def test_reopening_a_closed_deal_still_works(committing_client):
    client, headers, deal_id, _ = await _deal(committing_client)
    await client.post(
        f"/v1/api/deals/{deal_id}/close", json={"outcome": "won"}, headers=headers
    )

    reopened = await client.post(
        f"/v1/api/deals/{deal_id}/reopen", json={"stage": "negotiation"}, headers=headers
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["stage"] == "negotiation"
