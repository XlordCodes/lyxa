# tests/integration/test_a_cross_workspace_read_through_the_app.py
"""
A row one workspace cannot read is a failure here, not a support ticket.

The rest of the integration suite runs the app on the owner connection, which is
a superuser in CI, so row level security is bypassed for every request it makes.
That makes the suite blind to the class of bug this file is about: a route that
forgets to scope by tenant returns somebody else's row and the suite is green,
because the connection could see everything anyway.

So this file runs the real API as the application role - the role the product
connects as - and asks it for another workspace's row. Two things have to be
true for the answer to mean anything:

1. The app-role session sets app.current_tenant the way the app does. Without
   it every policy matches nothing, the whole database looks empty, and a
   cross-tenant test passes for the worst possible reason. The listener is
   registered in app_role_sessionmaker below, once, so no test can forget it.
2. The same client must be able to read its OWN workspace's row. That control
   is the difference between "the policy hid the other workspace" and "this
   connection sees nothing at all", and without it the test proves nothing.

RLS_APP_DATABASE_URL is required and its absence is a failure, not a skip: a
skip reports success for a check that never ran.
"""

import os
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.authentication.hashing import hash_password
from app.core.roles import ROLE_ADMIN
from app.database import get_db, get_identity_db, set_tenant_context
from app.main import app as fastapi_app
from app.models.auth import User
from app.models.crm import Contact

APP_ROLE_URL = os.environ.get("RLS_APP_DATABASE_URL")

pytestmark = pytest.mark.asyncio


def _workspace_with_admin(session: Session, tenant_id: int) -> User:
    """A committed workspace and its admin, because this session really commits."""
    session.execute(
        text(
            "INSERT INTO tenants (id, name, currency, created_at, legal_name, gstin, "
            "state_code, address_line1) "
            "VALUES (:id, :name, 'INR', now(), :legal, :gstin, '33', '1 Test Street') "
            "ON CONFLICT (id) DO UPDATE SET legal_name = :legal, gstin = :gstin, "
            "state_code = '33', address_line1 = '1 Test Street'"
        ),
        {
            "id": tenant_id,
            "name": f"Tenant {tenant_id}",
            "legal": f"Tenant {tenant_id} Pvt Ltd",
            "gstin": "33ABCDE1234F1Z5",
        },
    )
    role_id = session.execute(
        text(
            "INSERT INTO roles (tenant_id, name, description) "
            "VALUES (:tenant, :name, 'Owner of the workspace') "
            "ON CONFLICT (tenant_id, name) DO UPDATE SET name = EXCLUDED.name "
            "RETURNING id"
        ),
        {"tenant": tenant_id, "name": ROLE_ADMIN},
    ).scalar()
    user = User(
        email=f"cross_{uuid.uuid4().hex[:10]}@example.com",
        hashed_password=hash_password("SecurePass123!"),
        name=f"Admin {tenant_id}",
        tenant_id=tenant_id,
        role_id=role_id,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _contact(session: Session, tenant_id: int, owner_id: int, name: str) -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name=name,
        email=f"{uuid.uuid4().hex[:8]}@example.com",
        owner_id=owner_id,
    )
    session.add(contact)
    session.commit()
    session.refresh(contact)
    return contact


async def _headers(client, user: User) -> dict:
    response = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": "SecurePass123!"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def test_another_workspaces_contact_is_invisible_through_the_api(app_role_client):
    client, owner_session = app_role_client

    # Wide and random: these rows commit, so a fixed id range collides with
    # rows a previous run left behind and the next assertion reads the wrong one.
    base = 100_000 + uuid.uuid4().int % 800_000
    mine = _workspace_with_admin(owner_session, base)
    theirs = _workspace_with_admin(owner_session, base + 1)
    my_contact = _contact(owner_session, base, mine.id, "My Buyer")
    their_contact = _contact(owner_session, base + 1, theirs.id, "Their Buyer")

    headers = await _headers(client, mine)

    # The control: this connection really can read this workspace's rows. Without
    # it a database that looks empty would pass every isolation check below.
    own = await client.get("/v1/api/contacts", headers=headers)
    assert own.status_code == 200, own.text
    own_ids = {row["id"] for row in own.json()}
    assert my_contact.id in own_ids, (
        "the app role cannot see this workspace's own contact, so the isolation "
        f"checks below prove nothing: {sorted(own_ids)}"
    )

    # And it cannot see the other workspace's row, in a list or by id.
    assert their_contact.id not in own_ids, (
        "the contacts list returned another workspace's contact: "
        f"{their_contact.id} in {sorted(own_ids)}"
    )
    fetched = await client.get(f"/v1/api/contacts/{their_contact.id}", headers=headers)
    assert fetched.status_code in (403, 404), (
        "another workspace's contact was readable by id: "
        f"{fetched.status_code} {fetched.text[:200]}"
    )

    # The isolation itself, on the same connection, without the app in the way.
    # The API assertions above would pass even with row level security switched
    # off, because the repository scopes by tenant too - proved by pointing this
    # fixture at the owner connection, where they still passed. This read is the
    # one that only the policy can answer.
    from tests.conftest import app_role_sessionmaker

    _, AppRoleSession = app_role_sessionmaker()
    app_role_session = AppRoleSession()
    app_role_session.execute(
        text("SELECT set_config('app.current_tenant', :tenant, true)"),
        {"tenant": str(base)},
    )
    hidden = app_role_session.execute(
        text("SELECT id FROM contacts WHERE id = :id"), {"id": their_contact.id}
    ).all()
    assert hidden == [], (
        "the app role read another workspace's contact row with its own tenant "
        f"set: {hidden}. Row level security is not enforcing the policy."
    )
    visible = owner_session.execute(
        text("SELECT id FROM contacts WHERE id = :id"), {"id": their_contact.id}
    ).all()
    assert visible, (
        "the row is not in the database at all, so the check above proves nothing"
    )


async def test_the_shared_fixture_serves_the_api_as_the_products_role(app_role_client):
    """The fixture is only worth converting to if it really is the other role.

    A file converted to app_role_client is claiming to be under the policy. If
    the fixture ever pointed back at the owner connection, every converted file
    would silently go back to bypassing row level security while still looking
    converted - the same shape as a flag that promises freshness.
    """
    from tests.conftest import app_role_sessionmaker

    _, owner_session = app_role_client
    _, AppRoleSession = app_role_sessionmaker()
    app_role_session = AppRoleSession()

    served = app_role_session.execute(text("SELECT current_user")).scalar()
    seeds = owner_session.execute(text("SELECT current_user")).scalar()

    assert served != "postgres", (
        f"the app-role fixture is serving the API as {served}, which bypasses row "
        "level security, so every test using it proves nothing about the policy"
    )
    assert served != seeds, (
        f"the app and the seeding connection are both {served}; the fixture is not "
        "two connections and the isolation it reports is not real"
    )
