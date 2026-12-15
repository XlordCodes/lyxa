"""
The three routes that have to find a workspace before they can be confined to
one, exercised as the role the product connects as.

Sign in, sign up and the WhatsApp webhook all resolve a workspace as their first
act. On the owner connection the suite normally uses, that resolution worked
whatever the code did, because a superuser bypasses every policy. As crm_app
with RLS enforced - the posture the product deploys in - a plain session matches
no rows, so:

* a correct password came back as "Incorrect email or password",
* the tenants insert was rejected and signup answered 500,
* a correctly signed message from a linked number answered 404, and Meta
  retried then gave up.

So this file overrides the request session with an application-role session and
asserts the three paths work there. Set RLS_APP_DATABASE_URL to a DSN for
crm_app (CI sets it). Without it these tests FAIL rather than skip: a skip
reports success for a check that never ran.
"""
import hashlib
import hmac
import json
import os
import uuid

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.database import engine as owner_engine
from app.database import get_db, set_tenant_context
from app.main import app as fastapi_app
from app.models.tenant import Tenant

APP_ROLE_URL = os.environ.get("RLS_APP_DATABASE_URL")

pytestmark = pytest.mark.asyncio

PASSWORD = "Correct-Horse-9!"


@pytest.fixture(autouse=True)
def _the_application_role_connection_is_required():
    if not APP_ROLE_URL:
        pytest.fail(
            "RLS_APP_DATABASE_URL is not set, so the sign-in, sign-up and webhook tests did not "
            "run as the application role. This fails rather than skips because a skip reports "
            "success for a check that never ran. CI sets it on the pytest step."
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


def _owner_commit(statements):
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


def _remove_workspace(email: str, tenant_id: int) -> None:
    """Delete in foreign-key order: audit rows first, then the account, then the workspace."""
    _owner_commit([
        ("DELETE FROM audit_logs WHERE actor_id IN (SELECT id FROM users WHERE email = :email)", {"email": email}),
        ("DELETE FROM legal_acceptances WHERE user_id IN (SELECT id FROM users WHERE email = :email)", {"email": email}),
        ("DELETE FROM users WHERE email = :email", {"email": email}),
        ("DELETE FROM tenants WHERE id = :id", {"id": tenant_id}),
    ])


async def _register(client, email: str):
    return await client.post(
        "/v1/api/auth/register",
        json={"email": email, "password": PASSWORD, "name": "Application Role Tester"},
    )


async def test_sign_up_provisions_a_workspace_as_the_application_role(app_role, db_session):
    """
    Signup writes the tenants row itself, and that row has no tenant to be
    written under. Without the cross-tenant declaration the WITH CHECK rejects
    it and the route answers 500.
    """
    email = f"signup-{uuid.uuid4().hex[:12]}@example.com"
    response = await _register(app_role, email)
    assert response.status_code in (200, 201), response.text
    body = response.json()
    assert body["email"] == email
    assert body["tenant_id"]

    _remove_workspace(email, body["tenant_id"])


async def test_sign_in_accepts_the_right_password_as_the_application_role(app_role, db_session):
    """
    The account lookup cannot be tenant-scoped: at sign-in the tenant is what it
    is finding. Run on a plain session it matched nothing, so a correct password
    was refused as a wrong one.
    """
    email = f"signin-{uuid.uuid4().hex[:12]}@example.com"
    created = await _register(app_role, email)
    assert created.status_code in (200, 201), created.text
    tenant_id = created.json()["tenant_id"]

    response = await app_role.post(
        "/v1/api/auth/token",
        data={"username": email, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    assert response.json().get("access_token")

    # A wrong password is still refused: the fix must not turn the refusal off.
    refused = await app_role.post(
        "/v1/api/auth/token",
        data={"username": email, "password": PASSWORD + "x"},
    )
    assert refused.status_code == 401, refused.text

    _remove_workspace(email, tenant_id)


async def test_the_webhook_finds_its_workspace_as_the_application_role(
    app_role, db_session, monkeypatch
):
    """
    Routing is by the phone number id, which is what names the workspace, so
    that lookup reads across workspaces too. On a plain session it found
    nothing, the route answered 404, and every inbound message was lost to a
    retry loop that ended in a give-up.
    """
    secret = "test_secret_application_role"
    monkeypatch.setattr(settings, "WHATSAPP_APP_SECRET", secret)

    number_id = f"pn-{uuid.uuid4().hex[:10]}"
    with owner_engine.begin() as connection:
        tenant_id = connection.execute(
            text(
                "INSERT INTO tenants (name, wa_phone_number_id) "
                "VALUES (:name, :number_id) RETURNING id"
            ),
            {"name": "Webhook Application Role", "number_id": number_id},
        ).scalar()

    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "123456789",
                "changes": [
                    {
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "15550000001",
                                "phone_number_id": number_id,
                            },
                            "contacts": [{"profile": {"name": "Tester"}, "wa_id": "919999999998"}],
                            "messages": [
                                {
                                    "from": "919999999998",
                                    "id": f"wamid.{uuid.uuid4().hex[:16]}",
                                    "timestamp": "1600000000",
                                    "type": "text",
                                    "text": {"body": "Is the order ready?"},
                                }
                            ],
                        },
                        "field": "messages",
                    }
                ],
            }
        ],
    }
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    response = await app_role.post(
        "/v1/api/webhooks/whatsapp",
        content=body,
        headers={"X-Hub-Signature-256": signature, "Content-Type": "application/json"},
    )
    assert response.status_code == 200, response.text

    # The message landed in the workspace the number belongs to, not nowhere.
    stored = db_session.execute(
        text(
            "SELECT count(*) FROM chat_messages m "
            "JOIN conversations c ON c.id = m.conversation_id "
            "WHERE c.tenant_id = :tenant_id AND m.text = :body"
        ),
        {"tenant_id": tenant_id, "body": "Is the order ready?"},
    ).scalar()
    assert stored == 1

    _owner_commit([
        (
            "DELETE FROM message_status WHERE message_id IN (SELECT m.id FROM chat_messages m "
            "JOIN conversations c ON c.id = m.conversation_id WHERE c.tenant_id = :id)",
            {"id": tenant_id},
        ),
        (
            "DELETE FROM reply_suggestions WHERE message_id IN (SELECT m.id FROM chat_messages m "
            "JOIN conversations c ON c.id = m.conversation_id WHERE c.tenant_id = :id)",
            {"id": tenant_id},
        ),
        (
            "DELETE FROM chat_messages WHERE conversation_id IN "
            "(SELECT id FROM conversations WHERE tenant_id = :id)",
            {"id": tenant_id},
        ),
        ("DELETE FROM conversations WHERE tenant_id = :id", {"id": tenant_id}),
        ("DELETE FROM contacts WHERE tenant_id = :id", {"id": tenant_id}),
        ("DELETE FROM tenants WHERE id = :id", {"id": tenant_id}),
    ])
