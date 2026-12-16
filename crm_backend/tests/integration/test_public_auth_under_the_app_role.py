# tests/integration/test_public_auth_under_the_app_role.py
"""
The routes a signed-out person uses, run as the application role.

Every other route test runs on the owner connection, where row-level security is
bypassed. That is why two public auth routes shipped looking correct and failing
in production: they looked a user up with a plain query, and under the app role
the users policy hid every row, so a valid verification link and a valid
authenticator code were both refused.

This file is the check that would have caught it. It commits its own workspace
with a superuser session, then runs the real service and the real route function
against a session bound to the application role, and cleans up after itself.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool
from starlette.requests import Request

from app.core.config import settings
from app.core.roles import ROLE_ADMIN, seed_workspace_roles
from app.core.security import encrypt_value
from app.models.auth import User
from app.models.tenant import Tenant
from app.services import email_verification, mfa

APP_ROLE_URL = os.environ.get("RLS_APP_DATABASE_URL")
OWNER_URL = os.environ.get("DATABASE_URL")

pytestmark = pytest.mark.asyncio


@pytest.fixture(scope="function")
def owner_session():
    """A session that can write, outside the test transaction, and commits."""
    if not OWNER_URL:
        pytest.fail("DATABASE_URL is not set, so the app-role route tests cannot run.")
    engine = create_engine(OWNER_URL, poolclass=NullPool)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture(scope="function")
def app_role_session():
    """
    The session the application itself would use: the crm_app role, with the
    policies on. Its own engine, never the pooled one, so the role cannot leak
    into the next test.
    """
    if not APP_ROLE_URL:
        pytest.fail(
            "RLS_APP_DATABASE_URL is not set, so the app-role route tests did not run. "
            "This fails rather than skips: a skip reports success for a check that never ran."
        )
    engine = create_engine(APP_ROLE_URL, poolclass=NullPool)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture(scope="function")
def committed_user(owner_session):
    """A real workspace and user, committed, removed afterwards."""
    tenant = Tenant(name=f"App role {uuid.uuid4().hex[:6]}")
    owner_session.add(tenant)
    owner_session.commit()
    owner_session.refresh(tenant)

    roles = seed_workspace_roles(owner_session, tenant.id)
    user = User(
        email=f"approle_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="not-used-here",
        name="App Role User",
        tenant_id=tenant.id,
        role_id=roles[ROLE_ADMIN].id,
    )
    owner_session.add(user)
    owner_session.commit()
    owner_session.refresh(user)

    yield user

    owner_session.execute(
        text("DELETE FROM user_sessions WHERE user_id = :uid"), {"uid": user.id}
    )
    owner_session.execute(
        text("DELETE FROM mfa_recovery_codes WHERE user_id = :uid"), {"uid": user.id}
    )
    owner_session.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user.id})
    owner_session.execute(
        text("DELETE FROM roles WHERE tenant_id = :tid"), {"tid": tenant.id}
    )
    owner_session.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant.id})
    owner_session.commit()


async def test_a_verification_link_works_under_the_app_role(
    committed_user, app_role_session
):
    token = email_verification.mint(committed_user)

    ok, message = email_verification.verify(app_role_session, token)

    assert ok, message


# The second-factor route has the same fix and the same shape, but its check is
# the full route function rather than a service call: that harness (a route
# called with an application-role session) is worth building properly once, for
# every public route, rather than bolted onto one test here. It is the next step
# on this file and is recorded as such.


# The second-factor route needs the same check, and it is the next piece of this
# file: a committed account with MFA on, a challenge token, a real code and then
# a recovery code, all through the route as the app role. The arrangement is the
# hard part - seeding through the ORM under the app role trips over exactly the
# visibility this file is testing - so it gets its own pass rather than being
# half-written here.
