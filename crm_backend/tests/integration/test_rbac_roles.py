# tests/integration/test_rbac_roles.py
"""
Module: RBAC Roles Tests
Context: Pod B - Module 4 (RBAC & Security)

Three roles, and every route declares one: admin (users, workspace settings,
credentials, billing), member (everything operational), viewer (reads only).

These tests build a workspace with one user per role and drive the real routes,
so a route that forgot its role check, or a check pointed at the wrong role,
fails here.
"""

import uuid

import pytest

from app.authentication.hashing import hash_password
from app.authentication.router import create_access_token
from app.core.roles import ALL_ROLES, ROLE_ADMIN, ROLE_MEMBER, ROLE_VIEWER, seed_workspace_roles
from app.models.auth import Role, User
from app.models.tenant import Tenant
from app.models.crm import Contact


def _token_for(user: User) -> dict:
    token = create_access_token(
        data={"sub": user.email, "id": user.id, "tenant_id": user.tenant_id}
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def workspace_users(db_session):
    """One workspace, one user per role, plus a second workspace."""
    tenant = Tenant(name=f"RBAC {uuid.uuid4().hex[:6]}")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)

    roles = seed_workspace_roles(db_session, tenant.id)

    other = Tenant(name=f"Other {uuid.uuid4().hex[:6]}")
    db_session.add(other)
    db_session.commit()
    db_session.refresh(other)
    other_roles = seed_workspace_roles(db_session, other.id)

    users = {}
    for role_name in ALL_ROLES:
        user = User(
            email=f"{role_name}_{uuid.uuid4().hex[:8]}@example.com",
            name=role_name.title(),
            hashed_password=hash_password("SecurePass123!"),
            tenant_id=tenant.id,
            role_id=roles[role_name].id,
        )
        db_session.add(user)
        users[role_name] = user

    outsider = User(
        email=f"outsider_{uuid.uuid4().hex[:8]}@example.com",
        name="Outsider",
        hashed_password=hash_password("SecurePass123!"),
        tenant_id=other.id,
        role_id=other_roles[ROLE_ADMIN].id,
    )
    db_session.add(outsider)
    db_session.commit()
    for user in list(users.values()) + [outsider]:
        db_session.refresh(user)

    return {"tenant": tenant, "roles": roles, "users": users, "outsider": outsider, "other": other}


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------

def test_seeding_a_workspace_creates_exactly_the_three_roles(db_session, workspace_users):
    roles = db_session.query(Role).filter(Role.tenant_id == workspace_users["tenant"].id).all()
    assert sorted(role.name for role in roles) == sorted(ALL_ROLES)


def test_seeding_twice_does_not_duplicate_roles(db_session, workspace_users):
    before = db_session.query(Role).filter(Role.tenant_id == workspace_users["tenant"].id).count()
    seed_workspace_roles(db_session, workspace_users["tenant"].id)
    db_session.commit()
    after = db_session.query(Role).filter(Role.tenant_id == workspace_users["tenant"].id).count()
    assert before == after == len(ALL_ROLES)


@pytest.mark.asyncio
async def test_registration_seeds_all_three_roles(client):
    rid = uuid.uuid4().hex[:8]
    payload = {
        "email": f"fresh_{rid}@example.com",
        "password": "SecurePass123!",
        "name": "Fresh Owner",
    }
    res = await client.post("/v1/api/auth/register", json=payload)
    assert res.status_code in (200, 201), res.text

    token = await client.post(
        "/v1/api/auth/token",
        data={"username": payload["email"], "password": payload["password"]},
    )
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['access_token']}"}

    roles = await client.get("/v1/api/auth/roles", headers=headers)
    assert roles.status_code == 200
    # The invite form needs a role to offer for each of the three. A workspace
    # seeded with admin only could never grant anything but admin.
    assert sorted(role["name"] for role in roles.json()) == sorted(ALL_ROLES)


# ---------------------------------------------------------------------------
# Viewer reads, writes nothing
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_viewer_can_read_the_workspace(client, workspace_users):
    headers = _token_for(workspace_users["users"][ROLE_VIEWER])

    for path in ("/v1/api/contacts", "/v1/api/leads/", "/v1/api/deals/", "/v1/api/auth/users/me"):
        res = await client.get(path, headers=headers)
        assert res.status_code == 200, f"viewer could not read {path}: {res.text}"


@pytest.mark.asyncio
async def test_viewer_cannot_write_anything(client, workspace_users):
    headers = _token_for(workspace_users["users"][ROLE_VIEWER])

    attempts = [
        ("post", "/v1/api/contacts", {"name": "V Iewer", "email": f"v_{uuid.uuid4().hex[:6]}@example.com"}),
        ("post", "/v1/api/leads/", {"name": "V Lead", "phone": "+919000000001", "source": "api"}),
        ("post", "/v1/api/bulk/jobs", {"channel": "whatsapp", "template_name": "x", "recipients": ["+919000000002"]}),
        ("post", "/v1/api/messages", {"from_number": "+919000000003", "text": "hi"}),
    ]
    for method, path, body in attempts:
        res = await getattr(client, method)(path, json=body, headers=headers)
        assert res.status_code == 403, f"viewer wrote to {path}: {res.status_code} {res.text}"


# ---------------------------------------------------------------------------
# Member operates, cannot administer
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_member_can_create_operational_records(client, workspace_users):
    headers = _token_for(workspace_users["users"][ROLE_MEMBER])

    res = await client.post(
        "/v1/api/contacts",
        json={
            "name": "Mem Ber",
            "email": f"member_{uuid.uuid4().hex[:6]}@example.com",
        },
        headers=headers,
    )
    assert res.status_code == 201, res.text


@pytest.mark.asyncio
async def test_member_cannot_touch_users_roles_or_credentials(client, workspace_users):
    headers = _token_for(workspace_users["users"][ROLE_MEMBER])
    tenant_id = workspace_users["tenant"].id
    someone = workspace_users["users"][ROLE_VIEWER]

    attempts = [
        ("get", "/v1/api/auth/tenant/users", None),
        ("get", "/v1/api/auth/roles", None),
        ("post", "/v1/api/auth/users/invite", {"name": "X", "email": f"x_{uuid.uuid4().hex[:6]}@example.com", "role_id": workspace_users["roles"][ROLE_MEMBER].id}),
        ("delete", f"/v1/api/auth/users/{someone.id}", None),
        ("get", f"/v1/api/tenants/{tenant_id}", None),
        ("patch", f"/v1/api/tenants/{tenant_id}/credentials", {"resend_api_key": "re_x"}),
        ("get", "/v1/api/roles/", None),
    ]
    for method, path, body in attempts:
        kwargs = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        res = await getattr(client, method)(path, **kwargs)
        assert res.status_code == 403, f"member reached {path}: {res.status_code} {res.text}"


# ---------------------------------------------------------------------------
# Admin administers
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_admin_can_manage_users_and_credentials(client, db_session, workspace_users):
    headers = _token_for(workspace_users["users"][ROLE_ADMIN])
    tenant_id = workspace_users["tenant"].id

    # This test is about roles and credentials, not seats: the fixture already
    # fills the starter plan's three seats, so it moves the workspace up first
    # rather than being refused by the seat limit it is not testing.
    workspace_users["tenant"].plan = "growth"
    db_session.commit()

    users = await client.get("/v1/api/auth/tenant/users", headers=headers)
    assert users.status_code == 200

    invite = await client.post(
        "/v1/api/auth/users/invite",
        json={
            "name": "Invited Viewer",
            "email": f"invited_{uuid.uuid4().hex[:6]}@example.com",
            "role_id": workspace_users["roles"][ROLE_VIEWER].id,
        },
        headers=headers,
    )
    assert invite.status_code in (200, 201), invite.text

    credentials = await client.patch(
        f"/v1/api/tenants/{tenant_id}/credentials",
        json={"resend_api_key": "re_admin_set"},
        headers=headers,
    )
    assert credentials.status_code == 200, credentials.text


# ---------------------------------------------------------------------------
# Owner is an assignment, not a visibility boundary
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_member_sees_a_colleagues_contacts(client, db_session, workspace_users):
    tenant_id = workspace_users["tenant"].id
    owner = workspace_users["users"][ROLE_ADMIN]
    colleague = workspace_users["users"][ROLE_MEMBER]

    contact = Contact(
        tenant_id=tenant_id,
        owner_id=owner.id,
        name="Owned ByAdmin",
        email=f"owned_{uuid.uuid4().hex[:6]}@example.com",
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    headers = _token_for(colleague)
    listed = await client.get("/v1/api/contacts", headers=headers)
    assert listed.status_code == 200
    assert contact.id in {row["id"] for row in listed.json()}

    fetched = await client.get(f"/v1/api/contacts/{contact.id}", headers=headers)
    assert fetched.status_code == 200, fetched.text

    updated = await client.put(
        f"/v1/api/contacts/{contact.id}",
        json={"name": "Corrected"},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text


@pytest.mark.asyncio
async def test_another_workspace_cannot_read_the_contact(client, db_session, workspace_users):
    tenant_id = workspace_users["tenant"].id
    owner = workspace_users["users"][ROLE_ADMIN]

    contact = Contact(
        tenant_id=tenant_id,
        owner_id=owner.id,
        name="Tenant Scoped",
        email=f"scoped_{uuid.uuid4().hex[:6]}@example.com",
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    headers = _token_for(workspace_users["outsider"])
    res = await client.get(f"/v1/api/contacts/{contact.id}", headers=headers)
    assert res.status_code == 404


# ---------------------------------------------------------------------------
# Creating a role: only the three names the routes check
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_creating_a_role_rejects_a_name_the_routes_do_not_check(client, workspace_users):
    headers = _token_for(workspace_users["users"][ROLE_ADMIN])

    res = await client.post(
        "/v1/api/roles/",
        json={"name": "auditor", "description": "looks like it works"},
        headers=headers,
    )
    assert res.status_code == 400, res.text
    # A role nothing checks would look like a successful invite and then leave
    # the user unable to do anything.
    assert "auditor" in res.json()["detail"]
    assert ROLE_MEMBER in res.json()["detail"]


@pytest.mark.asyncio
async def test_creating_a_role_this_workspace_already_has_is_a_conflict(client, workspace_users):
    headers = _token_for(workspace_users["users"][ROLE_ADMIN])

    res = await client.post(
        "/v1/api/roles/",
        json={"name": ROLE_VIEWER, "description": "duplicate"},
        headers=headers,
    )
    assert res.status_code == 409, res.text
