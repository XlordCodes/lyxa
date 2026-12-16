# tests/integration/test_email_verification.py
"""
Proving an address, and what happens when nobody does.

The failure this guards is the quiet one: an account whose address was never
proven keeps working, and the day a password reset is needed the mail goes to an
address nobody owns.
"""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


def _sign_in(client, email: str, password: str = "SecurePass123!"):
    return client.post(
        "/v1/api/auth/token",
        data={"username": email, "password": password, "grant_type": "password"},
    )


async def test_a_new_account_can_sign_in_within_its_first_week(
    client: AsyncClient, make_workspace_user
):
    me = make_workspace_user()

    res = await _sign_in(client, me.email)

    assert res.status_code == 200, res.text


async def test_after_the_first_week_an_unproven_address_has_to_be_proven(
    client: AsyncClient, db_session, make_workspace_user
):
    me = make_workspace_user()
    db_session.expire_all()
    user = db_session.merge(me)
    user.created_at = datetime.now(timezone.utc) - timedelta(days=30)
    user.email_verified_at = None
    db_session.commit()

    res = await _sign_in(client, me.email)

    assert res.status_code == 403, res.text
    assert "not confirmed its email address" in res.text


async def test_verifying_marks_the_address_and_lets_the_account_in(
    client: AsyncClient, db_session, make_workspace_user
):
    from app.services import email_verification

    me = make_workspace_user()
    db_session.expire_all()
    user = db_session.merge(me)
    user.created_at = datetime.now(timezone.utc) - timedelta(days=30)
    user.email_verified_at = None
    db_session.commit()

    token = email_verification.mint(user)
    verified = await client.post("/v1/api/auth/email/verify", json={"token": token})
    assert verified.status_code == 200, verified.text
    assert verified.json()["verified"] is True

    db_session.expire_all()
    assert db_session.merge(me).email_verified_at is not None
    assert (await _sign_in(client, me.email)).status_code == 200


async def test_a_link_for_a_different_address_is_refused(
    client: AsyncClient, db_session, make_workspace_user
):
    from app.services import email_verification

    me = make_workspace_user()
    db_session.expire_all()
    user = db_session.merge(me)
    user.email_verified_at = None
    db_session.commit()

    token = email_verification.mint(user)
    user.email = f"moved_{user.id}@example.com"
    db_session.commit()

    res = await client.post("/v1/api/auth/email/verify", json={"token": token})

    assert res.status_code == 400, res.text
    db_session.expire_all()
    assert db_session.merge(me).email_verified_at is None


async def test_a_made_up_link_is_refused(client: AsyncClient, make_workspace_user):
    res = await client.post("/v1/api/auth/email/verify", json={"token": "not-a-token"})

    assert res.status_code == 400
    assert "not valid" in res.text


async def test_resend_sends_one_link_to_the_accounts_own_address(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    from app.integrations import email_client

    me = make_workspace_user()
    sent = []
    monkeypatch.setattr(
        email_client, "send_email", lambda **kwargs: sent.append(kwargs) or {"id": "test"}
    )

    res = await client.post("/v1/api/auth/email/resend", headers=headers_for(me))

    assert res.status_code == 200, res.text
    assert [message["to"] for message in sent] == [me.email]
    assert "token=" in sent[0]["html"]


async def test_resend_says_so_when_the_mail_cannot_be_sent(
    client: AsyncClient, make_workspace_user, headers_for, monkeypatch
):
    from app.integrations import email_client

    me = make_workspace_user()

    def _refuse(**kwargs):
        raise email_client.ResendError("provider refused")

    monkeypatch.setattr(email_client, "send_email", _refuse)
    res = await client.post("/v1/api/auth/email/resend", headers=headers_for(me))

    assert res.status_code == 502, res.text
    assert "could not be sent" in res.text


async def test_the_profile_says_whether_the_address_is_confirmed(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """The shell shows a banner from this flag, so the flag has to be true about the row."""
    me = make_workspace_user()
    db_session.expire_all()
    user = db_session.merge(me)
    user.email_verified_at = None
    db_session.commit()

    unconfirmed = await client.get("/v1/api/auth/users/me", headers=headers_for(me))
    assert unconfirmed.status_code == 200
    assert unconfirmed.json()["email_verified"] is False

    from app.services import email_verification

    db_session.expire_all()
    user = db_session.merge(me)
    token = email_verification.mint(user)
    await client.post("/v1/api/auth/email/verify", json={"token": token})

    confirmed = await client.get("/v1/api/auth/users/me", headers=headers_for(me))
    assert confirmed.json()["email_verified"] is True


async def test_a_verification_token_is_not_a_session(
    client: AsyncClient, db_session, make_workspace_user
):
    """The link goes through mailboxes; it must not also open the API."""
    from app.services import email_verification

    me = make_workspace_user()
    token = email_verification.mint(me)

    res = await client.get(
        "/v1/api/auth/users/me", headers={"Authorization": f"Bearer {token}"}
    )

    assert res.status_code == 401
