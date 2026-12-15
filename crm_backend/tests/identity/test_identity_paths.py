"""
Sign in, sign up and the WhatsApp webhook, run as the application role.

See conftest.py in this directory for why this posture exists and what it
catches that the owner-posture suite cannot.
"""
import hashlib
import hmac
import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database import engine as owner_engine
from app.models.auth import User
from app.services import password_reset

from .conftest import owner_commit, remove_workspace

pytestmark = pytest.mark.asyncio

PASSWORD = "Correct-Horse-9!"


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

    remove_workspace(email, body["tenant_id"])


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

    remove_workspace(email, tenant_id)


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

    owner_commit([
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


async def test_a_reset_request_finds_the_account_as_the_application_role(app_role):
    """
    Password reset already declared its cross-tenant lookup, so this is coverage
    of the posture rather than a fix: it holds the working example that the three
    broken routes were fixed against, and it fails here if a change to the reset
    path stops finding the account when the policies are on.

    The answer is the same for an address that exists and one that does not -
    the difference is exactly what an attacker would use - so the assertion is
    that both answer 202, and that the known address really did produce a reset
    row.
    """
    email = f"reset-{uuid.uuid4().hex[:12]}@example.com"
    created = await _register(app_role, email)
    assert created.status_code in (200, 201), created.text
    tenant_id = created.json()["tenant_id"]

    known = await app_role.post("/v1/api/auth/password-reset/request", json={"email": email})
    assert known.status_code == 202, known.text

    unknown = await app_role.post(
        "/v1/api/auth/password-reset/request",
        json={"email": f"nobody-{uuid.uuid4().hex[:12]}@example.com"},
    )
    assert unknown.status_code == 202, unknown.text
    assert unknown.json() == known.json(), "the answer must not say whether the address exists"

    with owner_engine.begin() as connection:
        issued = connection.execute(
            text(
                "SELECT count(*) FROM password_resets r JOIN users u ON u.id = r.user_id "
                "WHERE u.email = :email"
            ),
            {"email": email},
        ).scalar()
    assert issued >= 1, "a known address produced no reset row"

    owner_commit([
        ("DELETE FROM password_resets WHERE user_id IN (SELECT id FROM users WHERE email = :email)", {"email": email}),
    ])
    remove_workspace(email, tenant_id)



async def test_a_reset_sets_the_password_as_the_application_role(app_role):
    """
    The confirm half of the reset, run where the product runs.

    The reset path finds its row with a cross-tenant lookup, and that permission
    is transaction-local. Reading the user back after the commit opens a new
    transaction with no tenant, so the row is invisible: the password change is
    committed and the route answers 500 anyway. The assertion is both halves -
    the route answers, and the workspace trail records it - because a status-only
    check passes on a route that has already written the change it then denies.

    The token is minted through the service rather than the request route: the
    request half is covered above, and the route hands its email to a background
    task the test client never runs.
    """
    email = f"reset-{uuid.uuid4().hex[:12]}@example.com"
    created = await _register(app_role, email)
    assert created.status_code in (200, 201), created.text
    tenant_id = created.json()["tenant_id"]

    # Committed on the owner connection rather than the suite's session: the
    # application-role request opens its own connection, and a row that only
    # exists inside the suite's transaction is a row it cannot see.
    with Session(owner_engine) as minted_on:
        user = minted_on.query(User).filter(User.email == email).first()
        assert user is not None, "the account the reset is for was not created"
        token, _row = password_reset.mint(minted_on, user)
        minted_on.commit()

    done = await app_role.post(
        "/v1/api/auth/password-reset/confirm",
        json={"token": token, "new_password": "BrandNewPass123!"},
    )
    assert done.status_code == 204, done.text

    with owner_engine.begin() as connection:
        audited = connection.execute(
            text(
                "SELECT count(*) FROM audit_logs WHERE tenant_id = :tenant "
                "AND entity = 'User' AND changes::text LIKE '%emailed link%'"
            ),
            {"tenant": tenant_id},
        ).scalar()
    assert audited >= 1, "the reset was not written to the workspace trail"

    owner_commit([
        ("DELETE FROM password_resets WHERE user_id IN (SELECT id FROM users WHERE email = :email)", {"email": email}),
    ])
    remove_workspace(email, tenant_id)
