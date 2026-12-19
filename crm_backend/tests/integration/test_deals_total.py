# The deals board total is the pipeline's, not the loaded page's
#
# The class: a number computed from what happened to be loaded. The board asks
# the API for one page of deals and summed that page, so a pipeline with more
# deals than one page showed a total smaller than it holds, in the page header,
# where nothing on screen suggests it is partial. Reports answers the pipeline
# from the server; the board has to agree with it.
#
# The list endpoint now answers the value of everything matching the filters, in
# X-Total-Value-Cents, next to the row count it already answered - the same
# filters, so the two numbers describe the same set.

import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _lead_with_deal(client: AsyncClient, auth_headers, value_cents: int) -> int:
    lead = await client.post(
        "/v1/api/leads/",
        json={
            "name": f"Board Total {uuid.uuid4().hex[:6]}",
            "email": f"board_{uuid.uuid4().hex[:8]}@example.com",
        },
        headers=auth_headers,
    )
    assert lead.status_code == 201, lead.text
    lead_id = lead.json()["id"]
    converted = await client.post(
        f"/v1/api/leads/{lead_id}/convert",
        params={"value_cents": value_cents},
        headers=auth_headers,
    )
    assert converted.status_code == 200, converted.text
    return lead_id


async def test_the_total_value_covers_every_matching_deal_not_just_the_page(
    client: AsyncClient, auth_headers
):
    for value in (1000, 2000, 3000):
        await _lead_with_deal(client, auth_headers, value)

    everything = await client.get("/v1/api/deals/?skip=0&limit=1000", headers=auth_headers)
    assert everything.status_code == 200, everything.text
    all_deals = everything.json()
    expected_value = sum(deal["value_cents"] for deal in all_deals)
    assert len(all_deals) >= 3

    page = await client.get("/v1/api/deals/?skip=0&limit=2", headers=auth_headers)
    assert page.status_code == 200, page.text
    assert page.headers["X-Total-Count"] == str(len(all_deals))
    assert int(page.headers["X-Total-Value-Cents"]) == expected_value

    # The page really is a page: its own sum is smaller, which is why a total
    # computed from the rows would have been wrong.
    page_sum = sum(deal["value_cents"] for deal in page.json())
    assert page_sum < expected_value


async def test_the_value_total_follows_the_same_narrowing_as_the_rows(
    client: AsyncClient, auth_headers
):
    lead_id = await _lead_with_deal(client, auth_headers, 7000)

    narrowed = await client.get(
        f"/v1/api/deals/?skip=0&limit=1000&lead_id={lead_id}", headers=auth_headers
    )
    assert narrowed.status_code == 200, narrowed.text
    assert narrowed.headers["X-Total-Count"] == "1"
    assert int(narrowed.headers["X-Total-Value-Cents"]) == 7000
