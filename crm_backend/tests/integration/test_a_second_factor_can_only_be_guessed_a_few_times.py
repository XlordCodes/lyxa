# tests/integration/test_a_second_factor_can_only_be_guessed_a_few_times.py
"""
The class this covers: **a secret with no limit on how often it can be tried.**

The red team sent 120 wrong codes to `/mfa/verify` and got 120 ordinary
refusals, and then the right code still worked. Six digits is a million
possibilities, which is only enough while the guessing is slow or bounded, and
nothing bounded it: an attacker who already had the password could walk the
space at whatever rate the server would answer.

The cap is per account, five wrong codes in fifteen minutes, and a refused
attempt is not compared with the real code at all - a lockout that still checks
the code is still a guess. A right code clears the counter, so a person who
mistyped twice is not walking around with a shorter fuse.
"""

import time

import pytest
from httpx import AsyncClient

from app.services import mfa

pytestmark = pytest.mark.asyncio


def _code_now(secret: str) -> str:
    return mfa.code_at(secret, mfa.current_counter())


def _wrong_code(secret: str) -> str:
    return f"{(int(_code_now(secret)) + 1) % 1000000:06d}"


async def _enrol(client, headers):
    res = await client.post("/v1/api/auth/mfa/enrol", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["secret"]


async def _challenge(client, email):
    res = await client.post("/v1/api/auth/token", data={"username": email, "password": "ci_only_seed_password_12"})
    assert res.status_code == 200, res.text
    return res.json()["challenge_token"]


async def _signed_in_with_second_factor(client, make_workspace_user, headers_for):
    from tests.conftest import CONFIRM_PASSWORD

    me = make_workspace_user()
    secret = await _enrol(client, headers_for(me))
    await client.post("/v1/api/auth/mfa/confirm", json={"code": _code_now(secret)}, headers=headers_for(me))

    res = await client.post("/v1/api/auth/token", data={"username": me.email, "password": CONFIRM_PASSWORD})
    assert res.status_code == 200, res.text
    return me, secret, res.json()["challenge_token"]


async def test_a_run_of_wrong_codes_is_refused_rather_than_answered_forever(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The finding, in six requests: five wrong codes are ordinary refusals, the
    sixth is a lockout with a wait, and the right code does not get through
    while the lockout stands.
    """
    me, secret, challenge = await _signed_in_with_second_factor(client, make_workspace_user, headers_for)

    for i in range(mfa.MAX_FAILURES):
        res = await client.post(
            "/v1/api/auth/mfa/verify",
            json={"challenge_token": challenge, "code": _wrong_code(secret)},
        )
        assert res.status_code == 401, f"attempt {i + 1}: {res.text}"

    refused = await client.post(
        "/v1/api/auth/mfa/verify",
        json={"challenge_token": challenge, "code": _wrong_code(secret)},
    )
    assert refused.status_code == 429, refused.text
    assert "too many wrong codes" in refused.json()["detail"].lower()
    assert int(refused.headers["retry-after"]) > 0

    # The lockout does not check the code, so the right one waits too: the
    # alternative leaves the guessing running at the same rate, only with a
    # different answer.
    right = await client.post(
        "/v1/api/auth/mfa/verify",
        json={"challenge_token": challenge, "code": _code_now(secret)},
    )
    assert right.status_code == 429, right.text


async def test_the_lockout_ends_when_the_window_does(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """Refused for fifteen minutes, not forever: the wait is bounded and it ends."""
    me, secret, challenge = await _signed_in_with_second_factor(client, make_workspace_user, headers_for)

    for _ in range(mfa.MAX_FAILURES):
        await client.post(
            "/v1/api/auth/mfa/verify",
            json={"challenge_token": challenge, "code": _wrong_code(secret)},
        )
    assert mfa.locked_for(me.id) > 0

    # Fifteen minutes later, in the counter's own terms.
    later = time.time() + mfa.FAILURE_WINDOW_SECONDS + 1
    assert mfa.locked_for(me.id, now=later) == 0

    mfa.clear_failures(me.id)
    res = await client.post(
        "/v1/api/auth/mfa/verify",
        json={"challenge_token": challenge, "code": _code_now(secret)},
    )
    assert res.status_code == 200, res.text
    assert res.json().get("access_token")


async def test_a_right_code_clears_the_failures_behind_it(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """Two wrong codes and then the right one: the fuse is back to full length."""
    me, secret, challenge = await _signed_in_with_second_factor(client, make_workspace_user, headers_for)

    for _ in range(2):
        await client.post(
            "/v1/api/auth/mfa/verify",
            json={"challenge_token": challenge, "code": _wrong_code(secret)},
        )

    res = await client.post(
        "/v1/api/auth/mfa/verify",
        json={"challenge_token": challenge, "code": _code_now(secret)},
    )
    assert res.status_code == 200, res.text
    assert mfa.locked_for(me.id) == 0
    assert mfa._recent_failures(me.id) == []
