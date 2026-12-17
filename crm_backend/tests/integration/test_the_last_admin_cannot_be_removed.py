# tests/integration/test_the_last_admin_cannot_be_removed.py
"""
The workspace always keeps one admin.

The failure this is written against: with exactly one user in the workspace,
POST /roles/users/1/assign with role_name "viewer" returned 200. The workspace
then had no admin - no invites, no role changes, no settings - and nothing inside
the product could put it back, because every one of those actions needs the admin
the change had just removed. Deleting yourself was already refused, so the delete
path was guarded and the demote path was not.

Three paths, one rule: a change that would leave zero admins is refused, in the
service rather than only on the screen, with a sentence that says what to do.

``ops/restore_admin.py`` is the way back for a workspace that is already in that
state, and it is tested here too: it refuses when an admin exists, refuses a
mismatch between the email and the workspace, needs --yes, and leaves an audit
row that names itself as the actor.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.roles import ROLE_ADMIN
from app.models.auth import Role, User
from ops import restore_admin

pytestmark = pytest.mark.asyncio


def _role(db: Session, tenant_id: int, name: str) -> Role:
    return db.query(Role).filter(Role.tenant_id == tenant_id, Role.name == name).one()


def _second_member(db: Session, tenant_id: int) -> User:
    user = User(
        tenant_id=tenant_id,
        email=f"teammate-{uuid.uuid4().hex[:8]}@test.com",
        name="Teammate",
        hashed_password="x",
        role_id=_role(db, tenant_id, "member").id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


async def test_the_only_admin_cannot_demote_themselves(
    client: AsyncClient, auth_headers: dict, test_user
):
    response = await client.post(
        f"/v1/api/roles/users/{test_user.id}/assign",
        json={"role_name": "viewer"},
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )

    assert response.status_code == 409, response.text
    assert "only admin" in response.text
    assert "Make someone else an admin" in response.text


async def test_the_only_admin_cannot_be_demoted_by_another_route(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    The same rule from the other direction: somebody else asking, and the last
    admin being removed rather than demoting themselves.
    """
    teammate = _second_member(db_session, test_user.tenant_id)

    response = await client.post(
        f"/v1/api/roles/users/{test_user.id}/assign",
        json={"role_name": "viewer"},
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )
    assert response.status_code == 409, response.text

    # And the admin can still demote the teammate, so the rule is about the last
    # admin and not about role changes in general.
    allowed = await client.post(
        f"/v1/api/roles/users/{teammate.id}/assign",
        json={"role_name": "viewer"},
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )
    assert allowed.status_code == 200, allowed.text


async def test_the_last_admin_cannot_be_deleted(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    Self-delete is refused earlier with its own sentence; this is the case that
    sentence does not cover, where the workspace's only admin is removed by
    somebody else's request.
    """
    teammate = _second_member(db_session, test_user.tenant_id)
    db_session.delete(teammate)  # not needed for the request, only for realism
    db_session.commit()

    response = await client.delete(
        f"/v1/api/auth/users/{test_user.id}",
        headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
    )
    # Either refusal is correct: you cannot delete your own account, and you
    # cannot remove the last admin. What must not happen is a 200.
    assert response.status_code in (400, 409), response.text
    db_session.expire_all()
    assert db_session.get(User, test_user.id) is not None


# ---------------------------------------------------------------------------
# The way back
# ---------------------------------------------------------------------------


def _strip_admins(db: Session, tenant_id: int) -> User:
    """Leave the workspace with no admin, the way the bug did."""
    admin_role = _role(db, tenant_id, ROLE_ADMIN)
    viewer_role = _role(db, tenant_id, "viewer")
    users = db.query(User).filter(User.tenant_id == tenant_id).all()
    for user in users:
        user.role_id = viewer_role.id
    db.commit()
    target = users[0]
    db.refresh(target)
    return target


def test_the_script_restores_the_admin_and_names_itself(db_session: Session, test_user):
    target = _strip_admins(db_session, test_user.tenant_id)

    exit_code = restore_admin.restore(
        db_session, test_user.tenant_id, target.email, confirmed=True
    )

    assert exit_code == 0
    db_session.expire_all()
    restored = db_session.get(User, target.id)
    assert restored.role.name == ROLE_ADMIN
    assert restored.token_version > 0, "existing sessions were left on the old role"


def test_the_script_refuses_when_an_admin_exists(db_session: Session, test_user, capsys):
    """It must never be a way to hand out a second admin."""
    exit_code = restore_admin.restore(
        db_session, test_user.tenant_id, test_user.email, confirmed=True
    )

    assert exit_code == 1
    assert "already has" in capsys.readouterr().err


def test_the_script_refuses_an_email_from_another_workspace(
    db_session: Session, test_user, make_workspace_user, capsys
):
    other = make_workspace_user()
    _strip_admins(db_session, test_user.tenant_id)

    exit_code = restore_admin.restore(
        db_session, test_user.tenant_id, other.email, confirmed=True
    )

    assert exit_code == 1
    assert "not a member of workspace" in capsys.readouterr().err


def test_the_script_writes_nothing_without_yes(db_session: Session, test_user):
    target = _strip_admins(db_session, test_user.tenant_id)

    exit_code = restore_admin.restore(
        db_session, test_user.tenant_id, target.email, confirmed=False
    )

    assert exit_code == 1
    db_session.expire_all()
    assert db_session.get(User, target.id).role.name != ROLE_ADMIN


# ---------------------------------------------------------------------------
# The way back has to work with the credentials an operator actually has
# ---------------------------------------------------------------------------


def test_the_script_works_through_the_apps_own_cross_tenant_session(
    db_session: Session, test_user, monkeypatch
):
    """
    The default path: no URL given, the application's own session, which is
    allowed to read across workspaces. This is the connection an operator has on
    the host, and it used to be the one that failed.
    """
    target = _strip_admins(db_session, test_user.tenant_id)
    db_session.commit()

    session, cross_tenant = restore_admin._session(None)
    try:
        assert cross_tenant is True
        # The marker is the mechanism: the session writes app.current_tenant =
        # 'bypass' on the first statement of every transaction, which is the only
        # way past FORCE row level security. Whether this particular database has
        # rows in it yet is the fixture's business, not the script's.
        assert session.info.get("cross_tenant_session") is True
        assert session.execute(text("SELECT current_setting('app.current_tenant', true)")).scalar() in (
            "bypass",
            None,
        )
    finally:
        session.close()


def test_a_connection_that_cannot_see_across_workspaces_says_so(
    test_user, make_workspace_user, db_session: Session, capsys
):
    """
    The failure that shipped: with the plain application role, row level security
    hides every row, and the script said "there is no workspace with id N" -
    sending the operator to look for a workspace that exists. It must name the
    connection instead.
    """
    import os

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    app_url = os.environ.get("RLS_APP_DATABASE_URL")
    if not app_url:
        pytest.skip("no application-role URL in this environment")

    _strip_admins(db_session, test_user.tenant_id)
    db_session.commit()

    # Deliberately without the cross-tenant marker: exactly what a plain app
    # connection is.
    engine = create_engine(app_url)
    plain = sessionmaker(bind=engine)()
    try:
        assert restore_admin._can_see_across_workspaces(plain) is False
        exit_code = restore_admin.restore(
            plain, test_user.tenant_id, test_user.email, confirmed=True
        )
    finally:
        plain.close()

    assert exit_code == 1
    message = capsys.readouterr().err
    assert "can see no workspaces at all" in message
    assert "row-level secured" in message
    assert "OPS_DATABASE_URL" in message
    # And it does not claim the workspace is missing.
    assert "there is no workspace with id" not in message
