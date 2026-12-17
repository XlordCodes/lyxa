# tests/integration/test_a_conversion_shows_both_rows.py
"""
A conversion is two audit rows, and the lead's timeline has to show both.

Converting a lead writes the lead's own "convert" row and the deal's "create"
row. The timeline endpoint used to filter on the lead alone, so the person who
clicked Convert saw half of what their click did - the other half was only
visible in the deal's own trail, if they knew to go looking.
"""

import pytest

pytestmark = pytest.mark.asyncio


async def test_the_timeline_names_the_deal_the_lead_became(client, auth_headers):
    created = await client.post(
        "/v1/api/leads/", json={"name": "Timeline Buyer", "email": "timeline@example.com"}, headers=auth_headers
    )
    assert created.status_code in (200, 201), created.text
    lead_id = created.json()["id"]

    converted = await client.post(
        f"/v1/api/leads/{lead_id}/convert", params={"value_cents": 2500000}, headers=auth_headers
    )
    assert converted.status_code == 200, converted.text
    deal_id = converted.json()["id"]

    timeline = await client.get(f"/v1/api/leads/{lead_id}/timeline", headers=auth_headers)
    assert timeline.status_code == 200, timeline.text
    rows = timeline.json()

    lead_rows = [row for row in rows if row["entity"] == "Lead"]
    deal_rows = [row for row in rows if row["entity"] == "Deal"]
    assert any(row["action"] == "convert" for row in lead_rows), rows
    assert any(row["entity_id"] == deal_id for row in deal_rows), (
        f"the deal the lead became is not in its timeline: {rows}"
    )


async def test_the_timeline_still_names_only_this_leads_deal(client, auth_headers):
    """A second lead's conversion must not leak into the first lead's trail."""
    first = (await client.post("/v1/api/leads/", json={"name": "First Buyer"}, headers=auth_headers)).json()
    second = (await client.post("/v1/api/leads/", json={"name": "Second Buyer"}, headers=auth_headers)).json()
    first_deal = (
        await client.post(f"/v1/api/leads/{first['id']}/convert", params={"value_cents": 100}, headers=auth_headers)
    ).json()
    other_deal = (
        await client.post(f"/v1/api/leads/{second['id']}/convert", params={"value_cents": 200}, headers=auth_headers)
    ).json()

    rows = (await client.get(f"/v1/api/leads/{first['id']}/timeline", headers=auth_headers)).json()
    deal_ids = {row["entity_id"] for row in rows if row["entity"] == "Deal"}
    assert first_deal["id"] in deal_ids
    assert other_deal["id"] not in deal_ids, rows
