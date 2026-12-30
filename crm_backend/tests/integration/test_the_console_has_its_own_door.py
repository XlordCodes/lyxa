# tests/integration/test_the_console_has_its_own_door.py
"""
The platform console's door.

The console reads across workspaces, so its door is the most load-bearing check in
the product: one mistake and any customer's admin reads every other customer's
records. Three things it has to get right, and these tests are those three:

- **A normal session is refused.** Admin, member and viewer alike, because none of
  the workspace roles is the flag.
- **A workspace role called "owner" is refused.** The flag is a row in its own
  table; a role lives inside one workspace and is granted by that workspace's
  admin, so a role name must never open this door.
- **The owner reads through its own connection.** The owner session is bound to
  its own engine and marked cross-tenant, so a workspace it is not a member of is
  readable there and not through the app's session.
"""

import uuid

import pytest
from httpx import AsyncClient

from app import database, models

pytestmark = pytest.mark.asyncio

CONSOLE = "/v1/api/platform/me"


def _make_owner(db, user, note="test owner"):
    row = models.PlatformOwner(user_id=user.id, note=note)
    db.add(row)
    db.commit()
    return row


async def test_no_session_is_refused(client):
    res = await client.get(CONSOLE)
    assert res.status_code == 401, res.text


async def test_a_workspace_admin_is_refused(client, make_workspace_user, headers_for):
    me = make_workspace_user(role="admin")

    res = await client.get(CONSOLE, headers=headers_for(me))

    assert res.status_code == 403, res.text


async def test_a_member_and_a_viewer_are_refused(client, make_workspace_user, headers_for):
    member = make_workspace_user(role="member")
    viewer = make_workspace_user(role="viewer")

    assert (await client.get(CONSOLE, headers=headers_for(member))).status_code == 403
    assert (await client.get(CONSOLE, headers=headers_for(viewer))).status_code == 403


async def test_a_workspace_role_named_owner_is_refused(client, db_session, make_workspace_user, headers_for):
    """The door is the table, not a word in the role column."""
    from app.models.auth import Role

    me = make_workspace_user(role="admin")
    impostor_role = Role(name=f"owner_{uuid.uuid4().hex[:6]}", tenant_id=me.tenant_id)
    db_session.add(impostor_role)
    db_session.commit()
    me.role_id = impostor_role.id
    db_session.commit()

    res = await client.get(CONSOLE, headers=headers_for(me))

    assert res.status_code == 403, res.text


async def test_an_owner_is_let_in(client, db_session, make_workspace_user, headers_for):
    me = make_workspace_user(role="admin")
    _make_owner(db_session, me)

    res = await client.get(CONSOLE, headers=headers_for(me))

    assert res.status_code == 200, res.text
    assert res.json()["email"] == me.email


async def test_the_owner_reads_through_its_own_connection(db_session):
    """
    The console's session is its own engine, and it is the only thing that runs
    with the tenant policy switched off.

    The rows a test writes live in the test's own transaction, so this checks the
    two facts the console depends on rather than counting rows across workspaces:
    the session is bound to the console's engine, and it opens every transaction
    with ``app.current_tenant = 'bypass'``. The app's session never does - its
    setting is the workspace it belongs to.
    """
    from sqlalchemy import text

    owner_session = database.OwnerSessionLocal()
    try:
        assert owner_session.bind is database.owner_engine
        setting = owner_session.execute(
            text("SELECT current_setting('app.current_tenant', true)")
        ).scalar()
        assert setting == "bypass"
    finally:
        owner_session.close()

    # A session from the app's own factory is not the bypass: nothing but the
    # console's session opens a transaction with the policy switched off.
    app_session = database.SessionLocal()
    try:
        app_setting = app_session.execute(
            text("SELECT current_setting('app.current_tenant', true)")
        ).scalar()
    finally:
        app_session.close()
    assert app_setting != "bypass"
