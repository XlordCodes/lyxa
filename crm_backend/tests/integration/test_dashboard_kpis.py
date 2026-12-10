# tests/integration/test_dashboard_kpis.py
"""
The KPI card says "Revenue, 30 days", so the query has to mean it.

Before this, the number was SUM(deal.value_cents) over every deal ever created,
which is lifetime revenue wearing a 30-day label. A number that old money keeps
inflating is worse than no number: people make decisions from that card.
"""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.models.crm import Deal, Lead


@pytest.mark.asyncio
async def test_revenue_counts_only_the_last_thirty_days(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    lead = Lead(tenant_id=me.tenant_id, name="Window Test", owner_id=me.id, status="new")
    db_session.add(lead)
    db_session.commit()

    now = datetime.now(timezone.utc)
    db_session.add_all([
        Deal(tenant_id=me.tenant_id, lead_id=lead.id, value_cents=10_000, seller_id=me.id,
             created_at=now - timedelta(days=2)),
        Deal(tenant_id=me.tenant_id, lead_id=lead.id, value_cents=500_000, seller_id=me.id,
             created_at=now - timedelta(days=60)),
    ])
    db_session.commit()

    res = await client.get("/v1/api/analytics/dashboard/kpis", headers=headers_for(me))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total_revenue_cents"] == 10_000, body
    assert body["total_deals"] == 2, "the deal count is still every deal"
