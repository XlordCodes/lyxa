# tests/integration/test_a_support_view_is_a_window.py
"""
The support view: one workspace, read only, for a stated reason, for a while.

Four things this has to prove, because it is the only part of the console that
reads a customer's actual data. That it cannot be reached from a customer session.
That it cannot open without a reason. That what it shows is one workspace's own
rows and not the deployment's. And that the window ends - on its own, or when the
owner shuts it - rather than becoming a key somebody forgot about.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import models

pytestmark = pytest.mark.asyncio

OPEN = "/v1/api/platform/workspaces/{}/support"
READ = "/v1/api/platform/workspaces/{}/support/{}"
CLOSE = "/v1/api/platform/workspaces/{}/support/{}/close"


async def _workspace(seed, name, owner=False):
    from app.authentication import hashing
    from app.core.roles import seed_workspace_roles

    tenant = models.Tenant(name=f"{name} {uuid.uuid4().hex[:4]}")
    seed.add(tenant)
    seed.commit()
    seed.refresh(tenant)
    roles = seed_workspace_roles(seed, tenant.id)
    user = models.User(
        email=f"support_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hashing.hash_password("a-passphrase-the-test-knows"),
        name=f"{name} Admin",
        tenant_id=tenant.id,
        role_id=roles["admin"].id,
    )
    seed.add(user)
    seed.commit()
    seed.refresh(user)
    if owner:
        seed.add(models.PlatformOwner(user_id=user.id, note="support test"))
        seed.commit()
    return tenant, user


def _contact(seed, tenant, user, name):
    row = models.Contact(
        tenant_id=tenant.id,
        name=name,
        phone=f"+9198{uuid.uuid4().int % 10**8:08d}",
        owner_id=user.id,
    )
    seed.add(row)
    seed.commit()
    return row


async def test_a_customer_session_cannot_open_a_support_view(app_role_client, headers_for):
    client, seed = app_role_client
    target, _target_admin = await _workspace(seed, "Target")
    _mine, me = await _workspace(seed, "Mine")

    opened = await client.post(OPEN.format(target.id), headers=headers_for(me), json={"reason": "nope"})
    assert opened.status_code == 403, opened.text

    assert (
        seed.query(models.PlatformSupportSession)
        .filter(models.PlatformSupportSession.owner_id == me.id)
        .count()
        == 0
    )


async def test_opening_without_a_reason_is_refused(app_role_client, headers_for):
    client, seed = app_role_client
    target, _target_admin = await _workspace(seed, "Target")
    _mine, owner = await _workspace(seed, "Mine", owner=True)

    res = await client.post(OPEN.format(target.id), headers=headers_for(owner), json={"reason": ""})

    assert res.status_code in (400, 422), res.text


async def test_the_window_shows_one_workspace_and_its_own_rows(app_role_client, headers_for):
    client, seed = app_role_client
    target, target_admin = await _workspace(seed, "Target")
    other, other_admin = await _workspace(seed, "Other")
    _mine, owner = await _workspace(seed, "Mine", owner=True)
    _contact(seed, target, target_admin, "Target Contact")
    _contact(seed, other, other_admin, "Other Contact")

    opened = await client.post(
        OPEN.format(target.id),
        headers=headers_for(owner),
        json={"reason": "customer says invoices are missing"},
    )
    assert opened.status_code == 200, opened.text
    session_id = opened.json()["session_id"]

    res = await client.get(READ.format(target.id, session_id), headers=headers_for(owner))
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["id"] == target.id
    emails = {person["email"] for person in body["people"]}
    assert target_admin.email in emails
    assert other_admin.email not in emails, "another workspace's people were in this view"
    assert body["counts"]["contacts"] >= 1

    seed.expire_all()
    logged = (
        seed.query(models.PlatformAccessLog)
        .filter(models.PlatformAccessLog.owner_id == owner.id)
        .all()
    )
    assert [row.action for row in logged] == ["support_view"]
    assert logged[0].subject_tenant_id == target.id
    session = seed.query(models.PlatformSupportSession).filter_by(id=session_id).one()
    assert session.reason == "customer says invoices are missing"


async def test_a_window_that_ran_out_answers_nothing(app_role_client, headers_for):
    client, seed = app_role_client
    target, _target_admin = await _workspace(seed, "Target")
    _mine, owner = await _workspace(seed, "Mine", owner=True)

    opened = await client.post(OPEN.format(target.id), headers=headers_for(owner), json={"reason": "checking"})
    session_id = opened.json()["session_id"]

    seed.query(models.PlatformSupportSession).filter_by(id=session_id).update(
        {"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)}
    )
    seed.commit()

    res = await client.get(READ.format(target.id, session_id), headers=headers_for(owner))

    assert res.status_code == 403, res.text
    assert "closed" in res.json()["detail"].lower()


async def test_a_window_closed_by_the_owner_answers_nothing(app_role_client, headers_for):
    client, seed = app_role_client
    target, _target_admin = await _workspace(seed, "Target")
    _mine, owner = await _workspace(seed, "Mine", owner=True)

    opened = await client.post(OPEN.format(target.id), headers=headers_for(owner), json={"reason": "checking"})
    session_id = opened.json()["session_id"]

    closed = await client.post(CLOSE.format(target.id, session_id), headers=headers_for(owner))
    assert closed.status_code == 200, closed.text
    assert closed.json()["closed_at"] is not None

    res = await client.get(READ.format(target.id, session_id), headers=headers_for(owner))
    assert res.status_code == 403, res.text


async def test_a_window_opened_on_one_workspace_cannot_read_another(app_role_client, headers_for):
    client, seed = app_role_client
    target, _target_admin = await _workspace(seed, "Target")
    other, _other_admin = await _workspace(seed, "Other")
    _mine, owner = await _workspace(seed, "Mine", owner=True)

    opened = await client.post(OPEN.format(target.id), headers=headers_for(owner), json={"reason": "checking"})
    session_id = opened.json()["session_id"]

    res = await client.get(READ.format(other.id, session_id), headers=headers_for(owner))

    assert res.status_code == 403, res.text
