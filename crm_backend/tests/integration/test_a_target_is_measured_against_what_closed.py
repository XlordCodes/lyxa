# tests/integration/test_a_target_is_measured_against_what_closed.py
"""
A sales target, and what has actually been won against it.

Two things were missing and both are load-bearing for the number on the screen:

1. A deal recorded that it was won but not when. The only record of the moment was
   an audit row, so nothing could count what was sold inside a quarter. deals
   .closed_at now carries it, set when the deal closes and cleared when it is
   reopened.
2. There was no target at all - a weighted forecast with nothing to compare it to.

The class of bug this guards against is a number that looks right and is not: a
won deal counted in the quarter it was CREATED in rather than the one it closed
in, or a deal with no date quietly filed somewhere convenient. So the tests below
close deals, reopen one, leave one undated, and put two currencies on one board.
"""

import uuid

import pytest
from sqlalchemy import text

from app.models.crm import Deal, DealStage, SalesTarget

pytestmark = pytest.mark.asyncio


async def _deal(committing_client, value_cents: int = 50000):
    client, session = committing_client
    from tests.integration.test_an_audit_row_survives_its_request import (
        _headers,
        _workspace_and_admin,
    )

    user = _workspace_and_admin(session, 9500)
    headers = await _headers(client, user)
    lead = await client.post(
        "/v1/api/leads/", json={"name": f"Target {uuid.uuid4().hex[:6]}"}, headers=headers
    )
    assert lead.status_code in (200, 201), lead.text
    deal = await client.post(
        f"/v1/api/leads/{lead.json()['id']}/convert",
        params={"value_cents": value_cents},
        headers=headers,
    )
    assert deal.status_code == 200, deal.text
    return client, session, headers, deal.json()["id"], user


def _month():
    from datetime import date, timedelta

    today = date.today()
    start = today.replace(day=1)
    end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return start, end


async def test_a_won_deal_counts_in_the_period_it_closed_in(committing_client):
    client, _session, headers, deal_id, _user = await _deal(committing_client, 250000)
    start, end = _month()

    closed = await client.post(
        f"/v1/api/deals/{deal_id}/close", json={"outcome": "won"}, headers=headers
    )
    assert closed.status_code == 200, closed.text

    target = await client.post(
        "/v1/api/sales/targets",
        json={
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "amount_cents": 1000000,
            "currency": "INR",
        },
        headers=headers,
    )
    assert target.status_code == 201, target.text

    progress = await client.get("/v1/api/sales/targets/progress", headers=headers)
    assert progress.status_code == 200, progress.text
    row = progress.json()[0]
    assert row["achieved_cents"] == 250000, progress.json()
    assert row["remaining_cents"] == 750000
    assert row["percent"] == 25


async def test_a_deal_closed_outside_the_period_does_not_count(committing_client):
    client, _session, headers, deal_id, _user = await _deal(committing_client, 250000)
    start, end = _month()

    closed = await client.post(
        f"/v1/api/deals/{deal_id}/close", json={"outcome": "won"}, headers=headers
    )
    assert closed.status_code == 200, closed.text

    # A period that ended before this deal closed.
    from datetime import date, timedelta

    last_year_end = start - timedelta(days=1)
    last_year_start = last_year_end.replace(month=1, day=1)

    target = await client.post(
        "/v1/api/sales/targets",
        json={
            "period_start": last_year_start.isoformat(),
            "period_end": last_year_end.isoformat(),
            "amount_cents": 1000000,
            "currency": "INR",
        },
        headers=headers,
    )
    assert target.status_code == 201, target.text

    progress = await client.get("/v1/api/sales/targets/progress", headers=headers)
    row = progress.json()[0]
    assert row["achieved_cents"] == 0, "a deal closed today was counted in a period that ended before it"
    assert row["percent"] == 0


async def test_a_reopened_deal_stops_counting(committing_client):
    client, session, headers, deal_id, _user = await _deal(committing_client, 250000)
    start, end = _month()

    await client.post(f"/v1/api/deals/{deal_id}/close", json={"outcome": "won"}, headers=headers)
    await client.post(
        "/v1/api/sales/targets",
        json={
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "amount_cents": 1000000,
            "currency": "INR",
        },
        headers=headers,
    )
    before = (await client.get("/v1/api/sales/targets/progress", headers=headers)).json()[0]
    assert before["achieved_cents"] == 250000

    reopened = await client.post(
        f"/v1/api/deals/{deal_id}/reopen", json={}, headers=headers
    )
    assert reopened.status_code == 200, reopened.text

    session.expire_all()
    assert session.get(Deal, deal_id).closed_at is None, "a reopened deal kept its closing moment"

    after = (await client.get("/v1/api/sales/targets/progress", headers=headers)).json()[0]
    assert after["achieved_cents"] == 0, "a reopened deal still counted as sold"


async def test_a_won_deal_with_no_date_is_reported_rather_than_counted(committing_client):
    client, session, headers, deal_id, _user = await _deal(committing_client, 250000)
    start, end = _month()

    # A deal sitting in a won stage with no closing moment: what a row written
    # before closed_at existed looks like when the trail had no close row either.
    session.expire_all()
    deal = session.get(Deal, deal_id)
    won_stage = (
        session.query(DealStage)
        .filter(DealStage.tenant_id == deal.tenant_id, DealStage.is_won.is_(True))
        .first()
    )
    deal.stage_id = won_stage.id
    deal.closed_at = None
    session.commit()

    await client.post(
        "/v1/api/sales/targets",
        json={
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "amount_cents": 1000000,
            "currency": "INR",
        },
        headers=headers,
    )
    row = (await client.get("/v1/api/sales/targets/progress", headers=headers)).json()[0]
    assert row["achieved_cents"] == 0, "an undated won deal was guessed into a period"
    assert row["won_deals_without_a_date"] >= 1, (
        "the undated won deal vanished instead of being reported"
    )


async def test_setting_the_same_period_twice_replaces_the_target(committing_client):
    client, session, headers, _deal_id, user = await _deal(committing_client)
    start, end = _month()

    for amount in (1000000, 2000000):
        posted = await client.post(
            "/v1/api/sales/targets",
            json={
                "period_start": start.isoformat(),
                "period_end": end.isoformat(),
                "amount_cents": amount,
                "currency": "INR",
            },
            headers=headers,
        )
        assert posted.status_code == 201, posted.text

    session.expire_all()
    rows = session.query(SalesTarget).filter(SalesTarget.tenant_id == user.tenant_id).all()
    assert len(rows) == 1, f"two targets for one period: {[r.amount_cents for r in rows]}"
    assert rows[0].amount_cents == 2000000


async def test_two_currencies_are_measured_separately(committing_client):
    client, session, headers, deal_id, user = await _deal(committing_client, 250000)
    start, end = _month()

    # The deal is in the workspace's currency; a second target is set in another.
    await client.post(f"/v1/api/deals/{deal_id}/close", json={"outcome": "won"}, headers=headers)
    for code in ("INR", "USD"):
        posted = await client.post(
            "/v1/api/sales/targets",
            json={
                "period_start": start.isoformat(),
                "period_end": end.isoformat(),
                "amount_cents": 1000000,
                "currency": code,
            },
            headers=headers,
        )
        assert posted.status_code == 201, posted.text

    progress = (await client.get("/v1/api/sales/targets/progress", headers=headers)).json()
    by_currency = {row["currency"]: row for row in progress}
    assert by_currency["INR"]["achieved_cents"] == 250000
    assert by_currency["USD"]["achieved_cents"] == 0, (
        "a rupee deal was counted against a dollar target"
    )
