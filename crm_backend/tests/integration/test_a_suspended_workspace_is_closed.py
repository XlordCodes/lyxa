# tests/integration/test_a_suspended_workspace_is_closed.py
"""
Suspending a workspace, and what it means for the people inside it.

Suspension is the console's first action on a customer, so the tests here are
about the two ways it could go wrong. It could fail to close the door: a
suspended workspace whose people keep working is a lie told to whoever suspended
it. And it could close the wrong door: the console exists to reopen a workspace,
so an owner whose own workspace was suspended still has to reach it.

Nothing is deleted by a suspension - the rows stay - so "reinstating" is one more
request, not a restore.
"""

import uuid

import pytest

from app import models

pytestmark = pytest.mark.asyncio

SUSPEND = "/v1/api/platform/workspaces/{}/suspend"
REINSTATE = "/v1/api/platform/workspaces/{}/reinstate"
ME = "/v1/api/auth/users/me"
CONSOLE_ME = "/v1/api/platform/me"


PASSWORD = "a-passphrase-the-test-knows"


async def _workspace(seed, name, owner=False):
    """A committed workspace with an admin in it, and the admin's owner row."""
    from app.core.roles import seed_workspace_roles

    tenant = models.Tenant(name=f"{name} {uuid.uuid4().hex[:4]}")
    seed.add(tenant)
    seed.commit()
    seed.refresh(tenant)
    roles = seed_workspace_roles(seed, tenant.id)
    from app.authentication import hashing

    user = models.User(
        email=f"suspend_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hashing.hash_password(PASSWORD),
        name=f"{name} Admin",
        tenant_id=tenant.id,
        role_id=roles["admin"].id,
    )
    seed.add(user)
    seed.commit()
    seed.refresh(user)
    if owner:
        seed.add(models.PlatformOwner(user_id=user.id, note="suspend test"))
        seed.commit()
    return tenant, user


async def test_a_normal_session_cannot_suspend_a_workspace(
    app_role_client, headers_for
):
    client, seed = app_role_client
    target, _target_admin = await _workspace(seed, "Target")
    _mine, me = await _workspace(seed, "Mine")

    res = await client.post(SUSPEND.format(target.id), headers=headers_for(me), json={})

    assert res.status_code == 403, res.text


async def test_suspending_closes_the_workspace_and_is_written_down(
    app_role_client, headers_for
):
    """
    The whole action, end to end: the door closes, the record exists, and the
    door opens again.

    A workspace's own person is asked for a page they could read a moment ago;
    after the suspension the same request is refused, and after the reinstatement
    it works again. Anything less would pass with the check missing.
    """
    client, seed = app_role_client
    target, target_admin = await _workspace(seed, "Target")
    _mine, owner = await _workspace(seed, "Mine", owner=True)

    before = await client.get(ME, headers=headers_for(target_admin))
    assert before.status_code == 200, before.text

    res = await client.post(
        SUSPEND.format(target.id),
        headers=headers_for(owner),
        json={"reason": "unpaid invoice for three months"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["suspended_at"] is not None
    assert res.json()["suspended_reason"] == "unpaid invoice for three months"

    closed = await client.get(ME, headers=headers_for(target_admin))
    assert closed.status_code == 403, closed.text
    assert "suspended" in closed.json()["detail"].lower()

    seed.expire_all()
    rows = (
        seed.query(models.PlatformAccessLog)
        .filter(models.PlatformAccessLog.owner_id == owner.id)
        .order_by(models.PlatformAccessLog.id)
        .all()
    )
    assert [row.action for row in rows] == ["suspend"]
    assert rows[0].subject_tenant_id == target.id

    opened = await client.post(REINSTATE.format(target.id), headers=headers_for(owner))
    assert opened.status_code == 200, opened.text
    assert opened.json()["suspended_at"] is None

    after = await client.get(ME, headers=headers_for(target_admin))
    assert after.status_code == 200, after.text


async def test_the_owner_still_reaches_the_console_from_a_closed_workspace(
    app_role_client, headers_for
):
    """
    Closing the console's own door would be the worst bug this slice could ship:
    the person who has to reopen a workspace would be locked out by the same rule.
    """
    client, seed = app_role_client
    mine, owner = await _workspace(seed, "Owner Home", owner=True)
    _other, _other_admin = await _workspace(seed, "Other", owner=True)

    res = await client.post(SUSPEND.format(mine.id), headers=headers_for(owner), json={})
    assert res.status_code == 200, res.text

    console = await client.get(CONSOLE_ME, headers=headers_for(owner))
    assert console.status_code == 200, console.text


async def test_suspending_a_workspace_that_does_not_exist_is_a_404(
    app_role_client, headers_for
):
    client, seed = app_role_client
    _mine, owner = await _workspace(seed, "Mine", owner=True)

    res = await client.post(SUSPEND.format(10_000_000), headers=headers_for(owner), json={})

    assert res.status_code == 404, res.text


async def test_a_refused_suspend_writes_nothing_down(
    app_role_client, db_session, headers_for
):
    client, seed = app_role_client
    target, _target_admin = await _workspace(seed, "Target")
    _mine, me = await _workspace(seed, "Mine")

    await client.post(SUSPEND.format(target.id), headers=headers_for(me), json={})

    assert (
        db_session.query(models.PlatformAccessLog)
        .filter(models.PlatformAccessLog.owner_id == me.id)
        .count()
        == 0
    )


async def test_signing_in_is_refused_while_the_workspace_is_closed(
    app_role_client, headers_for
):
    """
    The refusal belongs at the door, not after the password.

    Without this the person types their password, is told they are signed in, and
    then every page they open says the workspace is suspended - which reads like
    a broken deployment rather than a closed account.
    """
    client, seed = app_role_client
    target, target_admin = await _workspace(seed, "Target")
    _mine, owner = await _workspace(seed, "Mine", owner=True)

    await client.post(SUSPEND.format(target.id), headers=headers_for(owner), json={})

    res = await client.post(
        "/v1/api/auth/token",
        data={"username": target_admin.email, "password": PASSWORD},
    )

    assert res.status_code == 403, res.text
    assert "suspended" in res.json()["detail"].lower()
