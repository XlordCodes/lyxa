# tests/integration/test_billing.py
"""
The plan a workspace is on, and the seat limit that comes with it.

The failure this is written against is a limit that exists only on a pricing
page: an invitation accepted past the allowance, or a downgrade that leaves the
workspace over its own limit with no warning.
"""

import pytest
from httpx import AsyncClient

from app import models
from app.services import plans

pytestmark = pytest.mark.asyncio


@pytest.fixture
def role_id_for(db_session):
    """The id of a role in this user's own workspace, for an invitation body."""
    from app.core.roles import seed_workspace_roles

    def _get(user, role: str = "member") -> int:
        return seed_workspace_roles(db_session, user.tenant_id)[role].id

    return _get


async def test_a_new_workspace_is_on_the_default_plan(
    client: AsyncClient, make_workspace_user, headers_for
):
    me = make_workspace_user()

    res = await client.get("/v1/api/billing", headers=headers_for(me))

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["plan"]["id"] == plans.DEFAULT_PLAN
    assert body["plan"]["current"] is True
    assert body["seats_used"] == 1
    assert body["seats_people"] == 1
    assert body["seats_pending"] == 0
    assert body["seats_left"] == body["seats_included"] - 1


async def test_the_catalogue_comes_back_with_the_current_plan_marked(
    client: AsyncClient, make_workspace_user, headers_for
):
    me = make_workspace_user()

    body = (await client.get("/v1/api/billing", headers=headers_for(me))).json()

    assert [entry["id"] for entry in body["plans"]] == list(plans.PLAN_ORDER)
    assert sum(1 for entry in body["plans"] if entry["current"]) == 1


async def test_an_invitation_past_the_seat_allowance_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for, role_id_for
):
    """The starter plan covers three people; the fourth invitation does not go out."""
    me = make_workspace_user()
    starter = plans.PLAN_CATALOGUE[plans.DEFAULT_PLAN]

    # Fill the workspace up to its allowance with invitations.
    for index in range(starter.seats_included - 1):
        res = await client.post(
            "/v1/api/auth/users/invite",
            json={"name": f"Seat {index}", "email": f"seat{index}@example.com", "role_id": role_id_for(me, "member")},
            headers=headers_for(me),
        )
        assert res.status_code == 201, res.text

    over = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "One More", "email": "onemore@example.com", "role_id": role_id_for(me, "member")},
        headers=headers_for(me),
    )

    assert over.status_code == 409
    assert "plan" in over.text.lower()
    # The workspace really is full: the two invitations that did go out took the
    # last two seats, so the screen and the check agree.
    billing = (await client.get("/v1/api/billing", headers=headers_for(me))).json()
    assert billing["seats_used"] == starter.seats_included
    assert billing["seats_left"] == 0
    # The refusal names the limit rather than failing silently later.
    assert str(starter.seats_included) in over.text


async def test_an_invitation_nobody_has_accepted_still_holds_its_seat(
    client: AsyncClient, db_session, make_workspace_user, headers_for, role_id_for
):
    """
    A pending invitation is a seat promised.

    Letting it go uncounted is how a workspace ends up over its limit with no
    warning: the admin invites ten people on a three-seat plan and finds out
    when the tenth clicks the link.
    """
    from datetime import datetime, timedelta, timezone

    from app.models.invite import Invite

    me = make_workspace_user()
    db_session.add(
        Invite(
            tenant_id=me.tenant_id,
            email="waiting@example.com",
            role_id=role_id_for(me, "member"),
            token_hash="a" * 64,
            expires_at=datetime.now(timezone.utc) + timedelta(days=2),
        )
    )
    db_session.commit()

    body = (await client.get("/v1/api/billing", headers=headers_for(me))).json()

    assert body["seats_pending"] == 1
    assert body["seats_people"] == 1
    assert body["seats_used"] == 2


async def test_a_bigger_plan_makes_room(
    client: AsyncClient, db_session, make_workspace_user, headers_for, role_id_for
):
    """
    A bigger plan makes room for the next invitation.

    The upgrade is written to the row here rather than posted to the route: a
    route that grants an upgrade for nothing is the red team's finding, so the
    move up is a purchase this product cannot take yet. What this still checks
    is the seat arithmetic - a bigger plan really does make the next invitation
    fit - which is the part that has nothing to do with who paid.
    """
    me = make_workspace_user()
    starter = plans.PLAN_CATALOGUE[plans.DEFAULT_PLAN]
    for index in range(starter.seats_included - 1):
        await client.post(
            "/v1/api/auth/users/invite",
            json={"name": f"Room {index}", "email": f"room{index}@example.com", "role_id": role_id_for(me, "member")},
            headers=headers_for(me),
        )

    full = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "Too Many", "email": "toomany@example.com", "role_id": role_id_for(me, "member")},
        headers=headers_for(me),
    )
    assert full.status_code in (402, 403, 409), full.text

    tenant = db_session.query(models.Tenant).filter(models.Tenant.id == me.tenant_id).one()
    tenant.plan = "growth"
    db_session.commit()

    now = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "After Upgrade", "email": "afterupgrade@example.com", "role_id": role_id_for(me, "member")},
        headers=headers_for(me),
    )
    assert now.status_code == 201, now.text


async def test_a_downgrade_below_the_people_already_here_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for, role_id_for
):
    me = make_workspace_user()
    # On Scale already, written to the row: posting the upgrade is refused now,
    # and this test is about the downgrade, not about how the workspace got big.
    tenant = db_session.query(models.Tenant).filter(models.Tenant.id == me.tenant_id).one()
    tenant.plan = "scale"
    db_session.commit()
    starter = plans.PLAN_CATALOGUE[plans.DEFAULT_PLAN]
    for index in range(starter.seats_included):
        await client.post(
            "/v1/api/auth/users/invite",
            json={"name": f"Down {index}", "email": f"down{index}@example.com", "role_id": role_id_for(me, "member")},
            headers=headers_for(me),
        )

    res = await client.post(
        "/v1/api/billing/plan", json={"plan": plans.DEFAULT_PLAN}, headers=headers_for(me)
    )

    assert res.status_code == 409
    assert "bigger plan" in res.text.lower()


async def test_only_an_admin_moves_the_workspace_to_another_plan(
    client: AsyncClient, make_workspace_user, headers_for
):
    viewer = make_workspace_user(role="viewer")

    res = await client.post(
        "/v1/api/billing/plan", json={"plan": "growth"}, headers=headers_for(viewer)
    )

    assert res.status_code == 403


async def test_an_unknown_plan_is_refused(
    client: AsyncClient, make_workspace_user, headers_for
):
    me = make_workspace_user()

    res = await client.post(
        "/v1/api/billing/plan", json={"plan": "enterprise-unlimited"}, headers=headers_for(me)
    )

    assert res.status_code == 422
