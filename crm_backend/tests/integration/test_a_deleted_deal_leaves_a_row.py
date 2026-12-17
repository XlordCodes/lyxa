# tests/integration/test_a_deleted_deal_leaves_a_row.py
"""
Deleting a deal says so, and the lead's trail still reads.

Two things were wrong. Deleting a deal wrote no row at all, so the lead's convert
row pointed at an id that no longer existed and nothing said why. And the delete
was never committed: the repo flushes, the service is the caller that commits,
and this path had no commit - so a deleted deal came back on the next request.

Both are measured here through a second connection, because a test that shares
the transaction cannot tell a committed delete from a flushed one.
"""

import pytest

pytestmark = pytest.mark.asyncio

CONFIRM = {"X-Confirm-Password": "SecurePass123!"}


async def _converted_lead(committing_client):
    client, session = committing_client
    from tests.integration.test_an_audit_row_survives_its_request import (
        _headers,
        _workspace_and_admin,
    )

    user = _workspace_and_admin(session, 9701)
    headers = await _headers(client, user)
    lead = await client.post("/v1/api/leads/", json={"name": "Delete Me"}, headers=headers)
    assert lead.status_code in (200, 201), lead.text
    deal = await client.post(
        f"/v1/api/leads/{lead.json()['id']}/convert", params={"value_cents": 1234}, headers=headers
    )
    assert deal.status_code == 200, deal.text
    return client, headers, lead.json()["id"], deal.json()["id"], user


async def test_the_delete_is_committed_and_written_down(committing_client, fresh_session):
    client, headers, lead_id, deal_id, user = await _converted_lead(committing_client)

    deleted = await client.delete(
        f"/v1/api/deals/{deal_id}", headers={**headers, **CONFIRM}
    )
    assert deleted.status_code == 204, deleted.text

    reader = fresh_session()
    from sqlalchemy import text

    still_there = reader.execute(
        text("select count(*) from deals where id = :id"), {"id": deal_id}
    ).scalar_one()
    assert still_there == 0, "the delete was flushed and not committed: the deal came back"

    row = reader.execute(
        text(
            "select action, changes from audit_logs where entity = 'Deal' "
            "and entity_id = :id and action = 'delete'"
        ),
        {"id": deal_id},
    ).mappings().first()
    assert row is not None, "deleting a deal left no row in the trail"
    assert row["changes"]["deleted"]["lead_id"] == lead_id, row["changes"]
    assert row["changes"]["deleted"]["converted_from_lead"] is True, row["changes"]


async def test_the_leads_trail_says_the_conversion_deal_is_gone(committing_client):
    client, headers, lead_id, deal_id, user = await _converted_lead(committing_client)

    deleted = await client.delete(f"/v1/api/deals/{deal_id}", headers={**headers, **CONFIRM})
    assert deleted.status_code == 204, deleted.text

    timeline = await client.get(f"/v1/api/leads/{lead_id}/timeline", headers=headers)
    assert timeline.status_code == 200, timeline.text
    rows = timeline.json()

    actions = [(row["entity"], row["action"]) for row in rows]
    assert ("Deal", "create") in actions, actions
    assert ("Deal", "delete") in actions, f"the trail does not say the deal was deleted: {actions}"
    assert ("Lead", "convert") in actions, actions
