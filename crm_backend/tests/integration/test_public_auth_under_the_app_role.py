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
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool
from starlette.requests import Request

from app.core.config import settings
from app.core.roles import ROLE_ADMIN, seed_workspace_roles
from app.core.security import encrypt_value
from app.database import set_tenant_context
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
    Session = sessionmaker(bind=engine)
    # Production sessions re-apply the tenant on every new transaction, because
    # the listener is registered on the application's sessionmaker. A session
    # built here has to be given the same listener or a route that commits twice
    # is tested against a database shape production never has.
    event.listen(Session, "after_begin", set_tenant_context)
    session = Session()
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


def _challenge_for(user_id: int, email: str) -> str:
    """The token the password step hands out, minted the way the login route mints it."""
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": email,
            "id": user_id,
            "purpose": "mfa_challenge",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def _request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/v1/api/auth/mfa/verify",
            "headers": [(b"user-agent", b"pytest")],
            "client": ("127.0.0.1", 1234),
        }
    )


def _seed_mfa_account():
    """
    An account with the second factor already on, written with SQL.

    Deliberately not the ORM: every read here would run as the owner and pass,
    and the point of the file is the request that runs as the application role.
    Plain inserts keep the arrangement out of the way of what is being tested.
    """
    from types import SimpleNamespace

    engine = create_engine(OWNER_URL, poolclass=NullPool)
    session = sessionmaker(bind=engine)()
    tenant_id = session.execute(
        text("INSERT INTO tenants (name) VALUES (:name) RETURNING id"),
        {"name": f"MFA role {uuid.uuid4().hex[:6]}"},
    ).scalar_one()
    roles = seed_workspace_roles(session, tenant_id)
    secret = mfa.generate_secret()
    user_id = session.execute(
        text(
            "INSERT INTO users (email, hashed_password, name, tenant_id, role_id, "
            "mfa_secret_encrypted, mfa_enabled_at, token_version) "
            "VALUES (:email, 'not-used-here', 'MFA Role User', :tid, :rid, :secret, now(), 0) "
            "RETURNING id"
        ),
        {
            "email": f"mfarole_{uuid.uuid4().hex[:8]}@example.com",
            "tid": tenant_id,
            "rid": roles[ROLE_ADMIN].id,
            "secret": encrypt_value(secret),
        },
    ).scalar_one()
    codes = mfa.issue_recovery_codes(
        session, SimpleNamespace(id=user_id, tenant_id=tenant_id)
    )
    session.commit()
    email = session.execute(
        text("SELECT email FROM users WHERE id = :uid"), {"uid": user_id}
    ).scalar_one()
    session.close()
    engine.dispose()
    return tenant_id, user_id, email, secret, codes


def _clean_up(tenant_id: int, user_id: int) -> None:
    engine = create_engine(OWNER_URL, poolclass=NullPool)
    session = sessionmaker(bind=engine)()
    for statement in (
        "DELETE FROM user_sessions WHERE user_id = :uid",
        "DELETE FROM mfa_recovery_codes WHERE user_id = :uid",
        "DELETE FROM users WHERE id = :uid",
    ):
        session.execute(text(statement), {"uid": user_id})
    session.execute(text("DELETE FROM roles WHERE tenant_id = :tid"), {"tid": tenant_id})
    session.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})
    session.commit()
    session.close()
    engine.dispose()


async def test_a_code_and_then_a_recovery_code_sign_in_under_the_app_role(app_role_session):
    """
    The second step of signing in, as the app role.

    This is the check that was missing when MFA shipped: the route resolved the
    user, then applied a tenant the request had never set, so the session update
    matched no rows - a correct code answered 500, a recovery code 401.
    """
    from fastapi import HTTPException

    from app.api.sessions import ChallengeIn, verify_mfa

    tenant_id, user_id, email, secret, codes = _seed_mfa_account()
    try:
        code = mfa.code_at(secret, mfa.current_counter(datetime.now(timezone.utc)))
        answer = verify_mfa(
            _request(),
            ChallengeIn(challenge_token=_challenge_for(user_id, email), code=code),
            app_role_session,
        )
        assert answer["access_token"]

        first = verify_mfa(
            _request(),
            ChallengeIn(challenge_token=_challenge_for(user_id, email), recovery_code=codes[0]),
            app_role_session,
        )
        assert first["access_token"]

        with pytest.raises(HTTPException) as refused:
            verify_mfa(
                _request(),
                ChallengeIn(
                    challenge_token=_challenge_for(user_id, email), recovery_code=codes[0]
                ),
                app_role_session,
            )
        assert refused.value.status_code == 401
    finally:
        _clean_up(tenant_id, user_id)
