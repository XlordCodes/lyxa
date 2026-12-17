"""
A deal converted before it was priced says so, rather than saying zero.

The activity feed told everyone "Converted lead to deal valued at 0.00 INR" for a
lead converted with no value, which is a statement about money nobody made: an
unpriced deal is the common case, and a deal really worth zero is the rare one.
The trail said the same thing for both, because value_cents 0 was all it carried.

So the row now records whether a value was set at all, and the feed says "with no
value set yet" instead of naming an amount. A priced conversion is unchanged,
which the second test keeps honest.
"""

import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _converted(committing_client, value_cents: int):
    client, session = committing_client
    from tests.integration.test_an_audit_row_survives_its_request import (
        _headers,
        _workspace_and_admin,
    )

    user = _workspace_and_admin(session, 9300 if value_cents == 0 else 9301)
    headers = await _headers(client, user)
    lead = await client.post(
        "/v1/api/leads/",
        json={"name": f"Unpriced {uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    assert lead.status_code in (200, 201), lead.text
    converted = await client.post(
        f"/v1/api/leads/{lead.json()['id']}/convert",
        params={"value_cents": value_cents},
        headers=headers,
    )
    assert converted.status_code == 200, converted.text
    return client, headers, lead.json()["id"], converted.json()["id"]


async def _convert_messages(client: AsyncClient, headers: dict) -> list[str]:
    feed = await client.get("/v1/api/audit/activity", headers=headers)
    assert feed.status_code == 200, feed.text
    return [row["message"] for row in feed.json() if "Converted lead" in row["message"]]


async def test_an_unpriced_conversion_does_not_claim_a_value(committing_client):
    client, headers, lead_id, _ = await _converted(committing_client, 0)

    timeline = await client.get(f"/v1/api/leads/{lead_id}/timeline", headers=headers)
    assert timeline.status_code == 200, timeline.text
    create = next(
        row
        for row in timeline.json()
        if row["entity"] == "Deal" and row["action"] == "create"
    )
    # the feed first: it is the part a person reads without opening the trail
    messages = await _convert_messages(client, headers)
    assert messages, "the conversion posted no activity at all"
    assert "0.00" not in messages[0], (
        f"the feed named an amount nobody set: {messages[0]}"
    )
    assert "no value set yet" in messages[0], messages

    assert create["changes"]["value_cents"]["new"] == 0, create["changes"]
    assert create["changes"]["value_set"]["new"] is False, (
        "the trail cannot tell an unpriced deal from one worth zero: "
        f"{create['changes']}"
    )


async def test_a_priced_conversion_still_names_its_amount(committing_client):
    client, headers, lead_id, _ = await _converted(committing_client, 123400)

    timeline = await client.get(f"/v1/api/leads/{lead_id}/timeline", headers=headers)
    create = next(
        row
        for row in timeline.json()
        if row["entity"] == "Deal" and row["action"] == "create"
    )
    assert create["changes"]["value_set"]["new"] is True, create["changes"]

    messages = await _convert_messages(client, headers)
    assert any("1,234.00" in message for message in messages), messages
