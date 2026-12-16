# tests/integration/test_mfa.py
"""
A second factor, from enrolment to signing in with it.

The failure this is written against is a second factor that only exists in the
settings screen: turned on, listed, and never asked for at the door.
"""

from datetime import datetime, timezone

import pytest
from httpx import AsyncClient

from app.services import mfa

pytestmark = pytest.mark.asyncio


def _code_now(secret: str) -> str:
    return mfa.code_at(secret, mfa.current_counter(datetime.now(timezone.utc)))


async def _enrol(client, headers) -> str:
    res = await client.post("/v1/api/auth/mfa/enrol", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["secret"]


async def _sign_in(client, email: str, password: str = "SecurePass123!"):
    return await client.post(
        "/v1/api/auth/token",
        data={"username": email, "password": password, "grant_type": "password"},
    )


async def test_enrolling_alone_does_not_turn_the_second_factor_on(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    secret = await _enrol(client, headers_for(me))

    assert secret
    db_session.expire_all()
    assert db_session.merge(me).mfa_enabled_at is None

    # Sign-in is unchanged: an enrolment nobody finished must not lock anybody out.
    assert (await _sign_in(client, me.email)).status_code == 200


async def test_a_code_from_the_app_turns_it_on_and_issues_recovery_codes(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    secret = await _enrol(client, headers_for(me))

    res = await client.post(
        "/v1/api/auth/mfa/confirm", json={"code": _code_now(secret)}, headers=headers_for(me)
    )

    assert res.status_code == 200, res.text
    codes = res.json()["recovery_codes"]
    assert len(codes) == mfa.RECOVERY_COUNT
    assert all("-" in code for code in codes)

    db_session.expire_all()
    assert db_session.merge(me).mfa_enabled_at is not None


async def test_a_wrong_code_does_not_turn_it_on(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    secret = await _enrol(client, headers_for(me))
    wrong = f"{(int(_code_now(secret)) + 1) % 1000000:06d}"

    res = await client.post(
        "/v1/api/auth/mfa/confirm", json={"code": wrong}, headers=headers_for(me)
    )

    assert res.status_code == 400
    db_session.expire_all()
    assert db_session.merge(me).mfa_enabled_at is None


async def test_signing_in_asks_for_the_code_once_it_is_on(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    secret = await _enrol(client, headers_for(me))
    await client.post("/v1/api/auth/mfa/confirm", json={"code": _code_now(secret)}, headers=headers_for(me))

    first = await _sign_in(client, me.email)

    assert first.status_code == 200
    body = first.json()
    assert body["mfa_required"] is True
    assert not body.get("access_token"), "the password alone must not buy a token"
    assert body["challenge_token"]


async def test_the_code_finishes_the_sign_in(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    secret = await _enrol(client, headers_for(me))
    await client.post("/v1/api/auth/mfa/confirm", json={"code": _code_now(secret)}, headers=headers_for(me))

    challenge = (await _sign_in(client, me.email)).json()["challenge_token"]
    res = await client.post(
        "/v1/api/auth/mfa/verify",
        json={"challenge_token": challenge, "code": _code_now(secret)},
    )

    assert res.status_code == 200, res.text
    token = res.json()["access_token"]
    me_res = await client.get("/v1/api/auth/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200


async def test_a_wrong_code_at_the_door_does_not_let_anyone_in(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    secret = await _enrol(client, headers_for(me))
    await client.post("/v1/api/auth/mfa/confirm", json={"code": _code_now(secret)}, headers=headers_for(me))

    challenge = (await _sign_in(client, me.email)).json()["challenge_token"]
    wrong = f"{(int(_code_now(secret)) + 1) % 1000000:06d}"
    res = await client.post(
        "/v1/api/auth/mfa/verify", json={"challenge_token": challenge, "code": wrong}
    )

    assert res.status_code == 401
    assert "not right" in res.text


async def test_a_recovery_code_works_once_and_only_once(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    secret = await _enrol(client, headers_for(me))
    codes = (
        await client.post(
            "/v1/api/auth/mfa/confirm", json={"code": _code_now(secret)}, headers=headers_for(me)
        )
    ).json()["recovery_codes"]

    challenge = (await _sign_in(client, me.email)).json()["challenge_token"]
    first = await client.post(
        "/v1/api/auth/mfa/verify",
        json={"challenge_token": challenge, "recovery_code": codes[0]},
    )
    assert first.status_code == 200, first.text

    challenge = (await _sign_in(client, me.email)).json()["challenge_token"]
    second = await client.post(
        "/v1/api/auth/mfa/verify",
        json={"challenge_token": challenge, "recovery_code": codes[0]},
    )
    assert second.status_code == 401, "a spent recovery code is spent"


async def test_the_same_code_twice_is_a_replay_not_a_second_sign_in(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    secret = await _enrol(client, headers_for(me))
    code = _code_now(secret)
    await client.post("/v1/api/auth/mfa/confirm", json={"code": code}, headers=headers_for(me))

    challenge = (await _sign_in(client, me.email)).json()["challenge_token"]
    first = await client.post("/v1/api/auth/mfa/verify", json={"challenge_token": challenge, "code": code})
    assert first.status_code == 200, first.text

    challenge = (await _sign_in(client, me.email)).json()["challenge_token"]
    second = await client.post("/v1/api/auth/mfa/verify", json={"challenge_token": challenge, "code": code})
    assert second.status_code == 401


async def test_a_challenge_token_cannot_be_used_as_an_access_token(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    secret = await _enrol(client, headers_for(me))
    await client.post("/v1/api/auth/mfa/confirm", json={"code": _code_now(secret)}, headers=headers_for(me))
    challenge = (await _sign_in(client, me.email)).json()["challenge_token"]

    res = await client.get(
        "/v1/api/auth/users/me", headers={"Authorization": f"Bearer {challenge}"}
    )

    assert res.status_code == 401


async def test_disabling_needs_the_password(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    secret = await _enrol(client, headers_for(me))
    await client.post("/v1/api/auth/mfa/confirm", json={"code": _code_now(secret)}, headers=headers_for(me))

    refused = await client.post(
        "/v1/api/auth/mfa/disable", json={"password": "not-my-password"}, headers=headers_for(me)
    )
    assert refused.status_code == 403

    allowed = await client.post(
        "/v1/api/auth/mfa/disable", json={"password": "SecurePass123!"}, headers=headers_for(me)
    )
    assert allowed.status_code == 200
    db_session.expire_all()
    assert db_session.merge(me).mfa_enabled_at is None
    assert (await _sign_in(client, me.email)).json().get("access_token")
