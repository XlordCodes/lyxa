# tests/integration/test_onboarding_invite.py
"""
Module: Onboarding And Invite Tests
Context: Pod B - Module 4 (RBAC & Security)

A brand-new workspace could not invite anyone. Registration resolved the admin
role with an unscoped lookup, which in RoleRepo meant "any workspace's admin",
so a new workspace's owner was bound to the first workspace's role. The new
workspace then had no role of its own: GET /auth/roles came back empty and
every invite was rejected with "Role not found in this workspace".

These tests register two workspaces through the real route and invite into each
one, so a regression here fails at the point a real signup would.
"""

import uuid

import pytest

from app.models.auth import Role, User


def _register_payload():
    rid = uuid.uuid4().hex[:8]
    return {
        "email": f"owner_{rid}@example.com",
        "password": "SecurePass123!",
        "name": f"Owner {rid}",
    }


async def _register(client, payload):
    res = await client.post("/v1/api/auth/register", json=payload)
    assert res.status_code in (200, 201), f"Registration failed: {res.text}"
    return res.json()


async def _login(client, payload):
    res = await client.post(
        "/v1/api/auth/token",
        data={"username": payload["email"], "password": payload["password"]},
    )
    assert res.status_code == 200, f"Login failed: {res.text}"
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.mark.asyncio
async def test_two_new_workspaces_each_get_their_own_admin_role_and_can_invite(client, db_session):
    first = _register_payload()
    second = _register_payload()

    await _register(client, first)
    await _register(client, second)

    first_headers = await _login(client, first)
    second_headers = await _login(client, second)

    # Each workspace has a role to hand out. Empty here was the bug: the owner
    # was holding another workspace's role, so this workspace had none.
    first_roles = (await client.get("/v1/api/auth/roles", headers=first_headers)).json()
    second_roles = (await client.get("/v1/api/auth/roles", headers=second_headers)).json()
    assert first_roles, "a new workspace has no roles to invite with"
    assert second_roles, "a new workspace has no roles to invite with"

    first_role_ids = {role["id"] for role in first_roles}
    second_role_ids = {role["id"] for role in second_roles}

    # Invite into each workspace, using a role that workspace returned.
    for headers, role_ids, label in (
        (first_headers, first_role_ids, "first"),
        (second_headers, second_role_ids, "second"),
    ):
        invite = {
            "name": f"Invitee {label}",
            "email": f"invitee_{label}_{uuid.uuid4().hex[:8]}@example.com",
            "role_id": sorted(role_ids)[0],
        }
        res = await client.post("/v1/api/auth/users/invite", json=invite, headers=headers)
        assert res.status_code in (200, 201), f"Invite into the {label} workspace failed: {res.text}"

    # The two workspaces' owners are not sharing a role row.
    first_owner = db_session.query(User).filter(User.email == first["email"]).one()
    second_owner = db_session.query(User).filter(User.email == second["email"]).one()
    assert first_owner.tenant_id != second_owner.tenant_id
    assert first_owner.role_id != second_owner.role_id

    first_role = db_session.query(Role).filter(Role.id == first_owner.role_id).one()
    second_role = db_session.query(Role).filter(Role.id == second_owner.role_id).one()
    assert first_role.name.lower() == "admin"
    assert second_role.name.lower() == "admin"
    # A tenant-scoped role must belong to its own tenant. A shared definition
    # (tenant_id NULL) is allowed on purpose.
    assert first_role.tenant_id in (None, first_owner.tenant_id)
    assert second_role.tenant_id in (None, second_owner.tenant_id)


@pytest.mark.asyncio
async def test_another_workspaces_role_cannot_be_invited_into_this_one(client, db_session):
    first = _register_payload()
    second = _register_payload()
    await _register(client, first)
    await _register(client, second)

    first_headers = await _login(client, first)
    second_headers = await _login(client, second)

    first_owner = db_session.query(User).filter(User.email == first["email"]).one()
    foreign_role = db_session.query(Role).filter(Role.id == first_owner.role_id).one()
    if foreign_role.tenant_id is None:
        pytest.fail(
            "Registration bound the owner to a shared global role, so this test has no "
            "tenant-scoped role to try to steal and would assert nothing. That is a "
            "fixture or registration defect, not a reason to report the case as covered."
        )

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={
            "name": "Wrong Role",
            "email": f"wrong_{uuid.uuid4().hex[:8]}@example.com",
            "role_id": foreign_role.id,
        },
        headers=second_headers,
    )
    assert res.status_code == 400
    assert "not available in this workspace" in res.json()["detail"].lower()
    assert "admin, member, viewer" in res.json()["detail"].lower()
