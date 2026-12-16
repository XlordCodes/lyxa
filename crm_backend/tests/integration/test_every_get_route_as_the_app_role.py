# tests/integration/test_every_get_route_as_the_app_role.py
"""
Every GET route, once, as the application role.

The rest of the suite runs on the owner connection, where row-level security is
bypassed. That is why two public auth routes could be broken for every real
request while 1500 tests passed: no test ever made a request the way production
does, with the crm_app role and the policies on.

This is the sweep that closes that class. It asks every GET route for an answer
and fails on a 500 - the shape a missing column, a policy that hides the row the
route then dereferences, or a migration that never ran all take. A 4xx is not a
failure here: a route refusing a caller is the route working.

Routes that call an outside service on the way (AI, WhatsApp, the payment
provider) are listed below with the reason, because a 500 there is about a
missing credential in this environment rather than about the database.
"""

import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.authentication.router import create_access_token
from app.core.roles import ROLE_ADMIN, seed_workspace_roles
from app.database import get_db
from app.main import app as fastapi_app
from app.models.auth import User
from app.models.tenant import Tenant

APP_ROLE_URL = os.environ.get("RLS_APP_DATABASE_URL")
OWNER_URL = os.environ.get("DATABASE_URL")

pytestmark = pytest.mark.asyncio

#: Routes whose 500 would be about this environment, not about the database:
#: they reach an outside service with a placeholder key.
EXTERNAL = {
    "/v1/api/whatsapp/status",
    "/v1/api/ai/conversations",
    "/v1/api/finance/payments-provider",
}


def _get_routes():
    """
    Every GET route that needs nothing in its path.

    Duck-typed rather than isinstance-filtered: under pytest the route objects
    can come from a second import of the framework, and an isinstance check then
    matches nothing and the sweep silently asks two routes. The count assertion
    below is what makes that loud.
    """
    # The OpenAPI document is what the app actually serves, and it does not
    # depend on how the routers happen to be mounted.
    for path, operations in fastapi_app.openapi().get("paths", {}).items():
        if "get" not in operations or "{" in path:
            continue
        yield path


@pytest.fixture(scope="function")
def committed_workspace():
    """A workspace with an admin, committed, removed afterwards."""
    if not OWNER_URL:
        pytest.fail("DATABASE_URL is not set, so the app-role sweep cannot run.")
    engine = create_engine(OWNER_URL, poolclass=NullPool)
    session = sessionmaker(bind=engine)()
    tenant = Tenant(name=f"Sweep {uuid.uuid4().hex[:6]}")
    session.add(tenant)
    session.commit()
    session.refresh(tenant)
    roles = seed_workspace_roles(session, tenant.id)
    user = User(
        email=f"sweep_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="not-used-here",
        name="Sweep Admin",
        tenant_id=tenant.id,
        role_id=roles[ROLE_ADMIN].id,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    try:
        yield session, tenant, user
    finally:
        session.execute(text("DELETE FROM user_sessions WHERE user_id = :uid"), {"uid": user.id})
        session.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user.id})
        session.execute(text("DELETE FROM roles WHERE tenant_id = :tid"), {"tid": tenant.id})
        session.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant.id})
        session.commit()
        session.close()
        engine.dispose()


async def test_no_get_route_answers_500_as_the_app_role(committed_workspace):
    from httpx import ASGITransport, AsyncClient

    owner_session, tenant, user = committed_workspace

    if not APP_ROLE_URL:
        pytest.fail(
            "RLS_APP_DATABASE_URL is not set, so the app-role sweep did not run. "
            "This fails rather than skips: a skip reports success for a check that never ran."
        )

    app_engine = create_engine(APP_ROLE_URL, poolclass=NullPool)
    AppSession = sessionmaker(bind=app_engine)

    def override_get_db():
        session = AppSession()
        try:
            yield session
        finally:
            session.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db
    token = create_access_token(
        data={"sub": user.email, "id": user.id, "tenant_id": tenant.id}
    )
    headers = {"Authorization": f"Bearer {token}"}

    broken = []
    checked = 0
    try:
        async with AsyncClient(
            transport=ASGITransport(app=fastapi_app), base_url="http://test", timeout=20.0
        ) as client:
            for route in _get_routes():
                if route in EXTERNAL:
                    continue
                checked += 1
                response = await client.get(route, headers=headers)
                if response.status_code >= 500:
                    broken.append((route, response.status_code, response.text[:300]))
    finally:
        fastapi_app.dependency_overrides.clear()
        app_engine.dispose()

    # A sweep that asked nothing would pass silently, which is the failure mode
    # this file exists to prevent.
    assert checked > 20, f"only {checked} GET routes were swept; the sweep is not doing its job"

    assert not broken, (
        "These GET routes answered 5xx as the application role, which is how every "
        "real request arrives:\n"
        + "\n".join(f"  {path} -> {status}: {body}" for path, status, body in broken)
    )
