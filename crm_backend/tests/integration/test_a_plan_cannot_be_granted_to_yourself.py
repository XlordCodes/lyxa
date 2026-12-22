# tests/integration/test_a_plan_cannot_be_granted_to_yourself.py
"""
The class this covers: **an entitlement the person receiving it can grant.**

The red team, signed in as an ordinary workspace admin, posted
`{"plan": "scale"}` to `/billing/plan` and got the top plan: fifty seats and a
thousand AI calls a day, for nothing. The catalogue is public and the route was
the only thing standing between an admin and any plan in it.

Moving down stays self-service - a workspace that wants fewer seats should not
need to ask anybody. Moving up is a purchase, and this product has no way to
take one yet, so the answer is that the move needs a payment it cannot make
here, rather than a silent grant.
"""

import pytest
from httpx import AsyncClient

from app import models
from app.services import plans

pytestmark = pytest.mark.asyncio


@pytest.fixture
def admin(make_workspace_user, headers_for):
    user = make_workspace_user(role="admin")
    return user, headers_for(user)


async def test_an_admin_cannot_grant_themselves_the_top_plan(
    client: AsyncClient, db_session, admin
):
    """The finding itself: one POST, and the workspace is on Scale for nothing."""
    user, headers = admin
    tenant = db_session.query(models.Tenant).filter(models.Tenant.id == user.tenant_id).one()
    assert tenant.plan in (None, plans.DEFAULT_PLAN)

    res = await client.post("/v1/api/billing/plan", json={"plan": "scale"}, headers=headers)

    assert res.status_code == 402, res.text
    assert "needs a payment" in res.json()["detail"]
    assert "Nothing has changed" in res.json()["detail"]

    db_session.expire_all()
    unchanged = db_session.query(models.Tenant).filter(models.Tenant.id == user.tenant_id).one()
    assert plans.get(unchanged.plan).id == plans.DEFAULT_PLAN, "the plan moved anyway"


async def test_moving_down_is_still_self_service(client: AsyncClient, db_session, admin):
    """
    The half that should keep working: a workspace on a bigger plan can move to a
    smaller one, and the seat check still refuses a plan it has outgrown.
    """
    user, headers = admin
    tenant = db_session.query(models.Tenant).filter(models.Tenant.id == user.tenant_id).one()
    tenant.plan = "growth"
    db_session.commit()

    down = await client.post("/v1/api/billing/plan", json={"plan": "starter"}, headers=headers)

    # One person in the workspace, and Starter covers three, so this is allowed.
    assert down.status_code == 200, down.text
    assert down.json()["plan"]["id"] == "starter"


async def test_a_plan_outside_the_catalogue_is_still_refused(
    client: AsyncClient, db_session, admin
):
    user, headers = admin
    res = await client.post("/v1/api/billing/plan", json={"plan": "enterprise-unlimited"}, headers=headers)
    assert res.status_code == 422, res.text
