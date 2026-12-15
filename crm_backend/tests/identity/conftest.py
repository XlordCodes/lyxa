"""
The suite's second posture: the routes that have to find a workspace before they
can be confined to one, run as the role the product runs as.

tests/conftest.py runs every request on the owner connection, which is a
superuser, so no row level security policy applies to it. That posture is worth
keeping: it is what catches a route that forgets its own tenant filter, because
nothing else is standing behind the filter. But it cannot catch the opposite
class - a route that resolves a workspace on a session that cannot see one -
because on a superuser connection that lookup works whatever the code does.

That is the class that produced three broken critical paths in one afternoon:
sign in answered 401 for a correct password, sign up answered 500, and the
WhatsApp webhook answered 404 for a linked number, so every inbound message was
lost. All three were green here, because the suite never ran as crm_app.

So this directory holds the routes where row level security is load-bearing
rather than a second line of defence: sign in, sign up, the webhook, ingest,
password reset and invite accept. Their requests run on an application-role
session with the policies on. A route added to this list has to work in the
posture the product deploys in, and the owner-posture suite still covers the
filter-forgetting class.

Set RLS_APP_DATABASE_URL to a DSN for crm_app (CI sets it). Without it these
tests FAIL rather than skip: a skip reports success for a check that never ran.
"""
import os

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app.database import engine as owner_engine
from app.database import get_db, set_tenant_context
from app.main import app as fastapi_app

APP_ROLE_URL = os.environ.get("RLS_APP_DATABASE_URL")


@pytest.fixture(autouse=True)
def _the_application_role_connection_is_required():
    if not APP_ROLE_URL:
        pytest.fail(
            "RLS_APP_DATABASE_URL is not set, so the identity-path tests did not run as the "
            "application role. This fails rather than skips because a skip reports success for a "
            "check that never ran. CI sets it on the pytest step."
        )


@pytest.fixture
def app_role(client):
    """
    The same client, with its request session opened as crm_app.

    Every request the product serves runs through a session like this one, so a
    route that only works on the owner connection is a route that does not work.
    """
    engine = create_engine(APP_ROLE_URL, pool_size=1, max_overflow=0)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    # The same listener the application's sessionmaker has: the tenant travels
    # with the transaction, and a request that resolves none reads nothing.
    event.listen(Session, "after_begin", set_tenant_context)

    previous = fastapi_app.dependency_overrides.get(get_db)

    def override_get_db():
        session = Session()
        try:
            yield session
        finally:
            session.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db
    try:
        yield client
    finally:
        if previous is None:
            fastapi_app.dependency_overrides.pop(get_db, None)
        else:
            fastapi_app.dependency_overrides[get_db] = previous
        engine.dispose()


def owner_commit(statements):
    """
    Run writes on the owner connection and commit them.

    The suite's db_session fixture holds its work in a transaction that is rolled
    back, so a row it creates is invisible to the application-role connection
    these tests use. Seeding and cleaning up therefore go through a connection
    that really commits.
    """
    with owner_engine.begin() as connection:
        for statement, params in statements:
            connection.execute(text(statement), params)


def remove_workspace(email: str, tenant_id: int) -> None:
    """Delete in foreign-key order: audit rows first, then the account, then the workspace."""
    owner_commit([
        ("DELETE FROM audit_logs WHERE actor_id IN (SELECT id FROM users WHERE email = :email)", {"email": email}),
        ("DELETE FROM legal_acceptances WHERE user_id IN (SELECT id FROM users WHERE email = :email)", {"email": email}),
        ("DELETE FROM users WHERE email = :email", {"email": email}),
        ("DELETE FROM tenants WHERE id = :id", {"id": tenant_id}),
    ])
