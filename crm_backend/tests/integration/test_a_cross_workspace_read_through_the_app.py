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


def app_role_sessionmaker():
    """
    A sessionmaker that connects as the product's role, with the tenant set.

    ``event.listen(SessionLocal, "after_begin", set_tenant_context)`` is what
    makes every request carry app.current_tenant. A bare sessionmaker does not
    inherit that listener, so the tenant is never set, the policies match
    nothing, and a cross-tenant read "fails" because the table is empty rather
    than because the row belongs to somebody else. One helper, used by every
    test here, so the next test cannot forget it.
    """
    engine = create_engine(APP_ROLE_URL, pool_size=2, max_overflow=0)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    event.listen(Session, "after_begin", set_tenant_context)
    return engine, Session


@pytest_asyncio.fixture(scope="function")
async def app_role_client():
    if not APP_ROLE_URL:
        pytest.fail(
            "RLS_APP_DATABASE_URL is not set, so the cross-workspace tests did not run. "
            "This fails rather than skips because a skip reports success for a check that "
            "never ran. ops/init-app-role.sh creates the role; tests/conftest.py sets this "
            "variable for the database the run owns."
        )

    engine, Session = app_role_sessionmaker()

    def override_get_db():
        # One session per request, the way the product does it. A single shared
        # session keeps its first transaction open, so after_begin fires once
        # and every later request inherits the first caller's tenant - which
        # made this fixture read a different workspace's rows and fail on its
        # own control before the isolation check ever ran.
        session = Session()
        try:
            yield session
        finally:
            session.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db
    fastapi_app.dependency_overrides[get_identity_db] = override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=fastapi_app), base_url="http://test", timeout=10.0
        ) as client:
            yield client, Session
    finally:
        fastapi_app.dependency_overrides.clear()
        engine.dispose()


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


async def test_another_workspaces_contact_is_invisible_through_the_api(
    committing_client, app_role_client
):
    _, owner_session = committing_client
    client, _ = app_role_client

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
    app_role_session = app_role_client[1]()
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
