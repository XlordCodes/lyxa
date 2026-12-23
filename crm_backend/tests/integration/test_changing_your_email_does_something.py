# Changing your email does something
#
# The class: **a request that is accepted, ignored and answered 200.**
#
# `UserUpdate` left email out of the schema, and pydantic ignores fields it does
# not know, so PUT /auth/users/me with a new address returned 200 and changed
# nothing. Email is the channel a password reset goes to, so the person who
# thought they had moved their address would never receive the reset that proves
# it - and nothing in the response said so.
#
# Now the address is part of the payload, the route checks it, stores it
# unproven and stops answering to the old one. Anything else in the body is
# refused rather than ignored: same defect, different field.

import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


def _signup(client: AsyncClient, email: str):
    return client.post(
        "/v1/api/auth/register",
        json={
            "name": "Mailbox Owner",
            "email": email,
            "password": "SecurePass123!",
            "accepted_terms_version": "2026-12-01",
            "accepted_privacy_version": "2026-12-01",
        },
    )


async def _token(client: AsyncClient, email: str) -> str:
    answer = await client.post(
        "/v1/api/auth/token", data={"username": email, "password": "SecurePass123!"}
    )
    assert answer.status_code == 200, answer.text
    return answer.json()["access_token"]


async def test_the_address_changes_and_the_old_one_stops_working(client: AsyncClient):
    old = f"before{uuid.uuid4().hex[:10]}@example.com"
    new = f"after{uuid.uuid4().hex[:10]}@example.com"
    assert (await _signup(client, old)).status_code in (200, 201)

    token = await _token(client, old)
    answer = await client.put(
        "/v1/api/auth/users/me", json={"email": new}, headers={"Authorization": f"Bearer {token}"}
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["email"] == new, "the response still shows the old address"

    # The old address is not an account any more; the new one is.
    old_login = await client.post(
        "/v1/api/auth/token", data={"username": old, "password": "SecurePass123!"}
    )
    assert old_login.status_code == 401, old_login.text
    assert (await _token(client, new))


async def test_a_new_address_is_unproven_until_it_is_confirmed(client: AsyncClient, db_session):
    old = f"unproven{uuid.uuid4().hex[:8]}@example.com"
    new = f"changed{uuid.uuid4().hex[:8]}@example.com"
    assert (await _signup(client, old)).status_code in (200, 201)
    token = await _token(client, old)

    await client.put(
        "/v1/api/auth/users/me", json={"email": new}, headers={"Authorization": f"Bearer {token}"}
    )

    from app.models.auth import User

    row = db_session.query(User).filter(User.email == new).one()
    assert row.email_verified_at is None, (
        "a moved address was left marked as proven, so a reset would go to a mailbox nobody has opened"
    )


async def test_an_address_on_another_account_is_refused(client: AsyncClient):
    mine = f"mine{uuid.uuid4().hex[:8]}@example.com"
    theirs = f"theirs{uuid.uuid4().hex[:8]}@example.com"
    assert (await _signup(client, mine)).status_code in (200, 201)
    assert (await _signup(client, theirs)).status_code in (200, 201)
    token = await _token(client, mine)

    answer = await client.put(
        "/v1/api/auth/users/me",
        json={"email": theirs.upper()},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert answer.status_code == 400, answer.text
    assert "another account" in answer.json()["detail"]


async def test_a_field_the_schema_does_not_know_is_refused(client: AsyncClient):
    mine = f"strict{uuid.uuid4().hex[:8]}@example.com"
    assert (await _signup(client, mine)).status_code in (200, 201)
    token = await _token(client, mine)

    answer = await client.put(
        "/v1/api/auth/users/me",
        json={"nickname": "not a field"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert answer.status_code == 422, answer.text
