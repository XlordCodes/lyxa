# tests/integration/test_the_console_lists_workspaces.py
"""
The console's workspace list, and the record it leaves.

Two things this has to get right beyond showing the right numbers. It reads across
workspaces, so the door matters as much here as on /platform/me: a normal session
is refused. And an owner reading customers' data has to be answerable afterwards,
so the list writes down who asked before it answers - a console that could show a
workspace without leaving a trace would be the thing nobody can audit later.
"""

import uuid

import pytest

from app import models

pytestmark = pytest.mark.asyncio

LIST = "/v1/api/platform/workspaces"


def _owner(db, user, note="console test"):
    row = models.PlatformOwner(user_id=user.id, note=note)
    db.add(row)
    db.commit()
    return row


async def test_a_normal_session_is_refused(client, make_workspace_user, headers_for):
    me = make_workspace_user(role="admin")

    res = await client.get(LIST, headers=headers_for(me))

    assert res.status_code == 403, res.text


async def test_an_owner_sees_every_workspace_with_its_plan_and_usage(
    app_role_client, headers_for
):
    """
    The list itself, read the way the product reads it.

    This one commits, because the console's session is a different connection and
    can only see what is really in the database - which is exactly the property the
    console depends on. Seeding goes through the owner session the fixture hands
    back; the request goes through the app.
    """
    from app.core.roles import seed_workspace_roles

    client, seed = app_role_client
    made = []
    for name in ("Console One", "Console Two"):
        tenant = models.Tenant(name=f"{name} {uuid.uuid4().hex[:4]}")
        seed.add(tenant)
        seed.commit()
        seed.refresh(tenant)
        roles = seed_workspace_roles(seed, tenant.id)
        user = models.User(
            email=f"console_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password="x",
            name="Console Admin",
            tenant_id=tenant.id,
            role_id=roles["admin"].id,
        )
        seed.add(user)
        seed.commit()
        seed.refresh(user)
        made.append((tenant, user))

    owner_user = made[0][1]
    seed.add(models.PlatformOwner(user_id=owner_user.id, note="list test"))
    seed.commit()

    res = await client.get(LIST, headers=headers_for(owner_user))

    assert res.status_code == 200, res.text
    rows = {row["id"]: row for row in res.json()}
    for tenant, _user in made:
        assert tenant.id in rows
        row = rows[tenant.id]
        assert row["plan"] in {"starter", "growth", "scale"}
        assert row["seats_people"] >= 1
        assert row["seats_included"] >= row["seats_people"]
        assert "last_activity" in row


async def test_the_list_is_written_down(app_role_client, headers_for):
    """
    The row exists after the answer, in the database, not only in a transaction.

    The record is written on the console's own connection - the only one the
    console_only policy admits - so the owner has to be committed before the
    request, exactly as in production.
    """
    from app.core.roles import seed_workspace_roles

    client, seed = app_role_client
    tenant = models.Tenant(name=f"Written Down {uuid.uuid4().hex[:4]}")
    seed.add(tenant)
    seed.commit()
    seed.refresh(tenant)
    roles = seed_workspace_roles(seed, tenant.id)
    owner = models.User(
        email=f"console_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        name="Console Owner",
        tenant_id=tenant.id,
        role_id=roles["admin"].id,
    )
    seed.add(owner)
    seed.commit()
    seed.refresh(owner)
    seed.add(models.PlatformOwner(user_id=owner.id, note="written down"))
    seed.commit()

    res = await client.get(LIST, headers=headers_for(owner))
    assert res.status_code == 200, res.text

    seed.expire_all()
    rows = (
        seed.query(models.PlatformAccessLog)
        .filter(models.PlatformAccessLog.owner_id == owner.id)
        .all()
    )
    assert [row.action for row in rows] == ["list"]
    assert rows[0].subject_tenant_id is None, "listing is not one workspace"


async def test_a_refused_list_writes_nothing_down(client, db_session, make_workspace_user, headers_for):
    me = make_workspace_user(role="admin")

    await client.get(LIST, headers=headers_for(me))

    assert (
        db_session.query(models.PlatformAccessLog)
        .filter(models.PlatformAccessLog.owner_id == me.id)
        .count()
        == 0
    )
