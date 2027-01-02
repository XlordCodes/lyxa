# tests/integration/test_a_month_starts_where_the_workspace_is.py
"""
A month starts on the workspace's clock, not the database's.

The bug this replaces: the sales summary grouped money with
`date_trunc("month", ts)` and nothing else, so the month an invoice counted in
was decided by whatever timezone the database session happened to be set to. The
same deployment could report the same invoice in December or January depending on
Postgres's configuration, and a shop reconciling against its own books had no way
to tell which it would get.

Established products answer this with a setting on the account - Stripe's
financial reports generate in the account's time zone, HubSpot's account time
zone localises analytics, Xero's reports follow the organisation's financial
settings, and Salesforce carries a default zone on the organisation and on each
user - so the workspace carries an IANA zone and every report period is grouped
in it.

Each test writes one invoice at an instant that falls in different months in
different zones, and asks the summary which month it landed in.
"""

from datetime import datetime, timezone

import pytest
from httpx import AsyncClient

from app.models.crm import Contact
from app.models.finance import Invoice
from app.models.tenant import Tenant

pytestmark = pytest.mark.asyncio


def _contact(db, tenant_id: int, name: str, owner_id: int) -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name=name,
        phone=f"+9198{abs(hash(name)) % 100000000:08d}",
        owner_id=owner_id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _workspace_says(db, tenant_id: int, zone: str, currency: str = "USD"):
    tenant = db.get(Tenant, tenant_id)
    tenant.timezone = zone
    tenant.currency = currency
    db.commit()


def _invoice_at(db, tenant_id: int, contact_id: int, amount: str, when: datetime) -> Invoice:
    invoice = Invoice(
        tenant_id=tenant_id,
        contact_id=contact_id,
        total_amount=amount,
        currency="USD",
        status="issued",
        issued_at=when,
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


async def _summary(client: AsyncClient, headers) -> dict:
    res = await client.get("/v1/api/analytics/sales-summary", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


async def test_the_first_hours_of_a_utc_month_are_the_new_month_in_kolkata(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """23:30 UTC on 31 December is 05:00 on 1 January in Kolkata."""
    me = make_workspace_user()
    _workspace_says(db_session, me.tenant_id, "Asia/Kolkata")
    buyer = _contact(db_session, me.tenant_id, "Buyer", me.id)
    _invoice_at(
        db_session,
        me.tenant_id,
        buyer.id,
        "1000.00",
        datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc),
    )

    body = await _summary(client, headers_for(me))
    by_month = {month["month"]: month for month in body["months"]}

    assert by_month["2027-01"]["invoiced_cents"] == 100000
    assert by_month["2026-12"]["invoiced_cents"] == 0


async def test_the_same_instant_is_the_old_month_in_a_utc_workspace(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """The same invoice, in a workspace that keeps UTC, is still December."""
    me = make_workspace_user()
    _workspace_says(db_session, me.tenant_id, "UTC")
    buyer = _contact(db_session, me.tenant_id, "Buyer", me.id)
    _invoice_at(
        db_session,
        me.tenant_id,
        buyer.id,
        "1000.00",
        datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc),
    )

    body = await _summary(client, headers_for(me))
    by_month = {month["month"]: month for month in body["months"]}

    assert by_month["2026-12"]["invoiced_cents"] == 100000
    assert by_month["2027-01"]["invoiced_cents"] == 0


async def test_a_summer_month_boundary_follows_british_summer_time(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """23:30 UTC on 30 June is 00:30 on 1 July in London, which is on BST then."""
    me = make_workspace_user()
    _workspace_says(db_session, me.tenant_id, "Europe/London")
    buyer = _contact(db_session, me.tenant_id, "Buyer", me.id)
    _invoice_at(
        db_session,
        me.tenant_id,
        buyer.id,
        "2500.00",
        datetime(2026, 6, 30, 23, 30, tzinfo=timezone.utc),
    )

    body = await _summary(client, headers_for(me))
    by_month = {month["month"]: month for month in body["months"]}

    assert by_month["2026-07"]["invoiced_cents"] == 250000
    assert by_month["2026-06"]["invoiced_cents"] == 0


async def test_a_zone_this_build_does_not_know_is_refused_by_name(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """A typo is refused where it is typed, not stored and quietly defaulted."""
    me = make_workspace_user()

    res = await client.patch(
        f"/v1/api/tenants/{me.tenant_id}",
        headers=headers_for(me),
        json={"timezone": "Asia/Kolkatta"},
    )

    assert res.status_code == 400, res.text
    assert "Asia/Kolkatta" in res.text


async def test_a_zone_behind_utc_keeps_the_last_hours_of_the_old_month(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """02:00 UTC on 1 March is 21:00 on 28 February in New York."""
    me = make_workspace_user()
    _workspace_says(db_session, me.tenant_id, "America/New_York")
    buyer = _contact(db_session, me.tenant_id, "Buyer", me.id)
    _invoice_at(
        db_session,
        me.tenant_id,
        buyer.id,
        "750.00",
        datetime(2026, 3, 1, 2, 0, tzinfo=timezone.utc),
    )

    body = await _summary(client, headers_for(me))
    by_month = {month["month"]: month for month in body["months"]}

    assert by_month["2026-02"]["invoiced_cents"] == 75000
    assert by_month["2026-03"]["invoiced_cents"] == 0
