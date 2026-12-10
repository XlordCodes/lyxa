# tests/integration/test_dashboard_kpis.py
"""
The KPI card says "Revenue, 30 days", so the query has to mean it.

It used to be SUM(deal.value_cents) over every deal ever created, then over the
deals of the last thirty days. Both are pipeline: a deal that was won yesterday
and paid nothing contributed its whole value to a card labelled Revenue. It is
now the money actually received in the window, grouped by the currency of the
invoice it paid, and deals do not appear in it at all.

The card also printed a hardcoded dollar sign. The total is now expressed in
the workspace currency, and payments made in another currency are reported
separately rather than added to it, because nothing in this workspace sets an
exchange rate.
"""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.models.crm import Contact, Deal, Lead
from app.models.finance import Invoice, Payment
from app.models.tenant import Tenant


def _invoice(db_session, me, contact, amount, currency):
    invoice = Invoice(
        tenant_id=me.tenant_id,
        contact_id=contact.id,
        total_amount=amount,
        currency=currency,
        status="partial",
    )
    db_session.add(invoice)
    db_session.commit()
    db_session.refresh(invoice)
    return invoice


@pytest.mark.asyncio
async def test_revenue_is_money_received_in_the_last_thirty_days(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    tenant = db_session.query(Tenant).filter(Tenant.id == me.tenant_id).first()
    tenant.currency = "INR"
    db_session.commit()

    contact = Contact(
        tenant_id=me.tenant_id,
        name="Revenue Test",
        email="revenue@test.com",
        owner_id=me.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    in_window = _invoice(db_session, me, contact, 1200, "INR")
    old = _invoice(db_session, me, contact, 900, "INR")

    now = datetime.now(timezone.utc)
    db_session.add_all([
        Payment(tenant_id=me.tenant_id, invoice_id=in_window.id, amount=1000,
                payment_date=now - timedelta(days=2)),
        # Paid 60 days ago: outside the window, so it must not appear.
        Payment(tenant_id=me.tenant_id, invoice_id=old.id, amount=900,
                payment_date=now - timedelta(days=60)),
    ])

    # A deal is pipeline, not revenue. Its value must not reach this card.
    lead = Lead(tenant_id=me.tenant_id, name="Window Test", owner_id=me.id, status="new")
    db_session.add(lead)
    db_session.commit()
    db_session.add(
        Deal(tenant_id=me.tenant_id, lead_id=lead.id, value_cents=500_000,
             seller_id=me.id, created_at=now - timedelta(days=2))
    )
    db_session.commit()

    res = await client.get("/v1/api/analytics/dashboard/kpis", headers=headers_for(me))
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["revenue_last_30_days_cents"] == 100_000, body
    assert body["currency"] == "INR", body
    assert body["revenue_in_other_currencies"] == [], body
    assert body["total_deals"] == 1, "the deal count is still every deal"


@pytest.mark.asyncio
async def test_revenue_in_another_currency_is_reported_not_added(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    A rupee and a dollar do not sum without an exchange rate. The workspace
    total stays in the workspace currency and the other payment is named
    beside it, instead of being dropped or quietly added as if 1 USD = 1 INR.
    """
    me = make_workspace_user()
    tenant = db_session.query(Tenant).filter(Tenant.id == me.tenant_id).first()
    tenant.currency = "INR"
    db_session.commit()

    contact = Contact(
        tenant_id=me.tenant_id,
        name="Mixed Currency",
        email="mixed@test.com",
        owner_id=me.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    rupees = _invoice(db_session, me, contact, 1200, "INR")
    dollars = _invoice(db_session, me, contact, 500, "USD")

    db_session.add_all([
        Payment(tenant_id=me.tenant_id, invoice_id=rupees.id, amount=1000),
        Payment(tenant_id=me.tenant_id, invoice_id=dollars.id, amount=250),
    ])
    db_session.commit()

    res = await client.get("/v1/api/analytics/dashboard/kpis", headers=headers_for(me))
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["revenue_last_30_days_cents"] == 100_000, body
    assert body["revenue_in_other_currencies"] == [
        {"currency": "USD", "amount_cents": 25_000}
    ], body
