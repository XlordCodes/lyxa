# One mailbox, one spelling
#
# The class: **a value compared one way and stored another.**
#
# Email is case-insensitive in the world and was compared with `=` here, so
# registering `Admin@example.com` and then `ADMIN@example.com` made two accounts,
# two workspaces and two admins for one mailbox, and signing in as
# `Admin@Example.com` answered 401 for the account that had just been created.
# A person locked out of their own workspace by the shift key.
#
# Now every address is stored and looked up lowercased, and a unique index on
# lower(email) is what stops a second one existing rather than a check somebody
# can forget to call.

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.config import settings

pytestmark = pytest.mark.asyncio


def _signup(client: AsyncClient, email: str):
    return client.post(
        "/v1/api/auth/register",
        json={
            "name": "Case Test",
            "email": email,
            "password": "SecurePass123!",
            "accepted_terms_version": settings.LEGAL_TERMS_VERSION,
            "accepted_privacy_version": settings.LEGAL_PRIVACY_VERSION,
        },
    )


async def test_the_same_mailbox_in_another_case_is_the_same_account(client: AsyncClient):
    local = f"case{uuid.uuid4().hex[:10]}"

    first = await _signup(client, f"{local}@example.com")
    assert first.status_code in (200, 201), first.text

    second = await _signup(client, f"{local.upper()}@Example.COM")
    assert second.status_code == 400, (
        "a capital letter made a second account for one mailbox: " + second.text
    )
    assert "already" in second.json()["detail"].lower(), second.json()


async def test_the_address_is_stored_lowercased(client: AsyncClient, db_session):
    local = f"store{uuid.uuid4().hex[:10]}"
    assert (await _signup(client, f"{local}@Example.com")).status_code in (200, 201)

    stored = db_session.execute(
        text("SELECT email FROM users WHERE lower(email) = :wanted"), {"wanted": f"{local}@example.com"}
    ).scalar_one()
    assert stored == stored.lower(), stored


async def test_signing_in_ignores_the_case_you_typed(client: AsyncClient):
    local = f"login{uuid.uuid4().hex[:10]}"
    password = "SecurePass123!"
    assert (await _signup(client, f"{local}@example.com")).status_code in (200, 201)

    answer = await client.post(
        "/v1/api/auth/token",
        data={"username": f"{local.upper()}@Example.com", "password": password},
    )
    assert answer.status_code == 200, answer.text
    assert answer.json().get("access_token")


def test_the_database_carries_the_unique_index(db_session):
    """
    A mechanism check, and named as one: the three tests above prove the
    behaviour, this one proves the thing that keeps the behaviour when a future
    route forgets to normalise. A check in a route is a check somebody can skip.
    """
    indexes = db_session.execute(
        text("SELECT indexdef FROM pg_indexes WHERE tablename = 'users'")
    ).scalars().all()
    assert any(
        "ix_users_email_lower" in definition and "UNIQUE" in definition.upper()
        for definition in indexes
    ), indexes
