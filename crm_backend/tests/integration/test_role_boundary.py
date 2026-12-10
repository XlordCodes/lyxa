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


def _headers_for(user: User) -> dict:
    token = create_access_token(
        data={"sub": user.email, "id": user.id, "tenant_id": user.tenant_id},
        expires_delta=timedelta(minutes=30),
    )
    return {"Authorization": f"Bearer {token}"}


def _role_in(db_session, tenant_id: int, name: str) -> Role:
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
    admin = _admin_in(db_session, tenant_id=1)
    outsider = _user_in(db_session, tenant_id=2)
    _role_in(db_session, tenant_id=1, name="manager")

    res = await client.post(
        f"/v1/api/roles/users/{outsider.id}/assign",
        json={"role_name": "manager"},
        headers=_headers_for(admin),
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
    admin = _admin_in(db_session, tenant_id=1)
    colleague = _user_in(db_session, tenant_id=1)
    manager = _role_in(db_session, tenant_id=1, name="manager")

    res = await client.post(
        f"/v1/api/roles/users/{colleague.id}/assign",
        json={"role_name": "manager"},
        headers=_headers_for(admin),
    )

    assert res.status_code == 200, res.text

    db_session.expire_all()
    assert db_session.get(User, colleague.id).role_id == manager.id


@pytest.mark.asyncio
async def test_invite_refuses_a_role_from_another_workspace(client: AsyncClient, db_session):
    admin = _admin_in(db_session, tenant_id=1)
    foreign_role = _role_in(db_session, tenant_id=2, name="admin")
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
    admin = _admin_in(db_session, tenant_id=1)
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
    admin = _admin_in(db_session, tenant_id=1)
    staff = _role_in(db_session, tenant_id=1, name="staff")
    email = f"invitee_{uuid.uuid4().hex[:8]}@example.com"

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "Invitee", "email": email, "role_id": staff.id},
        headers=_headers_for(admin),
    )

    assert res.status_code == 201, res.text
    assert res.json()["user"]["role_name"] == "staff"
