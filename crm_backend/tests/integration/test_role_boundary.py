# tests/integration/test_role_boundary.py
"""
Roles are workspace-scoped grants.

Two ways to get a grant into the wrong workspace, both closed here:

- assigning a role to a user who belongs to another workspace, which handed that
  user a role inside a workspace they are not a member of
- inviting a user with a role id from another workspace (or an id that does not
  exist), which surfaced as a 500 or silently imported a foreign role
"""

import uuid
from datetime import timedelta

import pytest
from httpx import AsyncClient

from app.authentication.hashing import hash_password
from app.authentication.router import create_access_token
from app.models.auth import Role, User
from app.models.tenant import Tenant


def _confirmed(headers: dict) -> dict:
    """The same headers plus the password, for the routes that ask for it again."""
    return {**headers, "X-Confirm-Password": "SecurePass123!"}


def _headers_for(user: User) -> dict:
    token = create_access_token(
        data={"sub": user.email, "id": user.id, "tenant_id": user.tenant_id},
        expires_delta=timedelta(minutes=30),
    )
    return {"Authorization": f"Bearer {token}"}


def _workspace(db_session) -> int:
    """
    A workspace of this test's own.

    These tests used to hardcode tenant 1, which works on a database built from
    scratch and collides with a real one: workspace 1 already has its roles, so
    inserting another 'admin' raised a unique-constraint error. A test suite that
    only passes on a fresh install is lying about the case that matters.
    """
    tenant = Tenant(name=f"WS {uuid.uuid4().hex[:8]}")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant.id


def _role_in(db_session, tenant_id: int, name: str) -> Role:
    existing = (
        db_session.query(Role)
        .filter(Role.tenant_id == tenant_id, Role.name == name)
        .first()
    )
    if existing is not None:
        return existing

    role = Role(tenant_id=tenant_id, name=name)
    db_session.add(role)
    db_session.commit()
    db_session.refresh(role)
    return role


def _user_in(db_session, tenant_id: int, role_id: int = None) -> User:
    user = User(
        email=f"user_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name=f"User {tenant_id}",
        tenant_id=tenant_id,
        role_id=role_id,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def _admin_in(db_session, tenant_id: int) -> User:
    admin_role = _role_in(db_session, tenant_id, "admin")
    return _user_in(db_session, tenant_id, role_id=admin_role.id)


@pytest.mark.asyncio
async def test_an_admin_cannot_assign_a_role_to_a_user_in_another_workspace(
    client: AsyncClient, db_session
):
    workspace = _workspace(db_session)
    admin = _admin_in(db_session, tenant_id=workspace)
    outsider = _user_in(db_session, tenant_id=_workspace(db_session))
    _role_in(db_session, tenant_id=workspace, name="member")

    res = await client.post(
        f"/v1/api/roles/users/{outsider.id}/assign",
        json={"role_name": "member"},
        headers=_confirmed(_headers_for(admin)),
    )

    # Not found, not forbidden: the target is outside the caller's workspace, so
    # its existence is not the caller's business either.
    assert res.status_code == 404, res.text

    db_session.expire_all()
    assert db_session.get(User, outsider.id).role_id is None


@pytest.mark.asyncio
async def test_an_admin_can_still_assign_a_role_inside_their_workspace(
    client: AsyncClient, db_session
):
    workspace = _workspace(db_session)
    admin = _admin_in(db_session, tenant_id=workspace)
    colleague = _user_in(db_session, tenant_id=workspace)
    member = _role_in(db_session, tenant_id=workspace, name="member")

    res = await client.post(
        f"/v1/api/roles/users/{colleague.id}/assign",
        json={"role_name": "member"},
        headers=_confirmed(_headers_for(admin)),
    )

    assert res.status_code == 200, res.text

    db_session.expire_all()
    assert db_session.get(User, colleague.id).role_id == member.id


@pytest.mark.asyncio
async def test_invite_refuses_a_role_from_another_workspace(client: AsyncClient, db_session):
    workspace = _workspace(db_session)
    admin = _admin_in(db_session, tenant_id=workspace)
    foreign_role = _role_in(db_session, tenant_id=_workspace(db_session), name="admin")
    email = f"invitee_{uuid.uuid4().hex[:8]}@example.com"

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "Invitee", "email": email, "role_id": foreign_role.id},
        headers=_headers_for(admin),
    )

    assert res.status_code == 400, res.text
    assert db_session.query(User).filter(User.email == email).first() is None


@pytest.mark.asyncio
async def test_invite_refuses_a_role_that_does_not_exist(client: AsyncClient, db_session):
    admin = _admin_in(db_session, tenant_id=_workspace(db_session))
    email = f"invitee_{uuid.uuid4().hex[:8]}@example.com"

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "Invitee", "email": email, "role_id": 987654},
        headers=_headers_for(admin),
    )

    # A bad id used to reach the database and come back as a 500.
    assert res.status_code == 400, res.text
    assert db_session.query(User).filter(User.email == email).first() is None


@pytest.mark.asyncio
async def test_invite_accepts_a_role_from_the_same_workspace(client: AsyncClient, db_session):
    workspace = _workspace(db_session)
    admin = _admin_in(db_session, tenant_id=workspace)
    viewer_role = _role_in(db_session, tenant_id=workspace, name="viewer")
    email = f"invitee_{uuid.uuid4().hex[:8]}@example.com"

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "Invitee", "email": email, "role_id": viewer_role.id},
        headers=_headers_for(admin),
    )

    assert res.status_code == 201, res.text
    assert res.json()["user"]["role_name"] == "viewer"
