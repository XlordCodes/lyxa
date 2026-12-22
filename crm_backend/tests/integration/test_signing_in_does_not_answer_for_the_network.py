# tests/integration/test_signing_in_does_not_answer_for_the_network.py
"""
The two small holes the finding-6 re-test found in the sign-in path.

**One valid account cleared the network bucket.** The per-network counter is
what stops spraying across many accounts, because a per-account counter cannot
see it. A successful sign-in cleared that bucket as well as the account's own,
so anyone holding one real account could spray nineteen guesses, sign in, and
spray nineteen more, for as long as they liked. A correct password for one
account says nothing about the other addresses the same caller is trying.

**An unknown address answered faster than a known one.** bcrypt ran only when
the account existed, so an unknown address came back in about 88ms and a real
one in about 300ms. That difference is the whole of what enumerating accounts
needs, from a request nobody needs an account to make.
"""

import pytest
from httpx import AsyncClient

from app.authentication import hashing
from app.authentication import router as auth_router
from tests.conftest import CONFIRM_PASSWORD

pytestmark = pytest.mark.asyncio


def _reset_counters():
    auth_router._failed_login_attempts.clear()


async def test_one_successful_sign_in_does_not_clear_the_networks_failures(
    client: AsyncClient, make_workspace_user
):
    """
    Nineteen wrong guesses, one right sign-in, then a twentieth wrong one: the
    network is full, so it is refused. On the code this replaces the successful
    sign-in emptied the bucket and the twentieth was an ordinary 401, which is
    the spray the bucket exists to stop.
    """
    _reset_counters()
    user = make_workspace_user()

    # Nineteen guesses spread across nineteen addresses: that is the spray the
    # network bucket is for. One address taking nineteen failures would fill the
    # account's own bucket first, which is a different guard.
    for i in range(auth_router.MAX_IP_ATTEMPTS):
        wrong = await client.post(
            "/v1/api/auth/token",
            data={"username": f"spray-{i}@example.com", "password": "not-the-password"},
        )
        assert wrong.status_code == 401, wrong.text

    right = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": CONFIRM_PASSWORD},
    )
    assert right.status_code == 200, right.text

    after = await client.post(
        "/v1/api/auth/token",
        data={"username": "spray-final@example.com", "password": "not-the-password-again"},
    )
    assert after.status_code == 429, (
        "the successful sign-in cleared the network's failures, so the spray "
        f"starts again from zero: {after.text}"
    )
    assert "this network" in after.json()["detail"].lower(), after.text


async def test_the_networks_counter_still_expires_with_time(
    client: AsyncClient, make_workspace_user, monkeypatch
):
    """
    The other half: not clearing it must not mean it never empties. A failure
    older than the window no longer counts, so a person who mistyped last hour
    can sign in now.
    """
    _reset_counters()
    user = make_workspace_user()

    stale = 0.0  # a long time ago, in the counter's own terms
    auth_router._failed_login_attempts[("ip", "testclient")] = [
        stale for _ in range(auth_router.MAX_IP_ATTEMPTS)
    ]

    right = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": CONFIRM_PASSWORD},
    )
    assert right.status_code == 200, right.text


async def test_an_unknown_address_still_runs_the_password_hash(
    client: AsyncClient, monkeypatch
):
    """
    The timing oracle, pinned without timing it: the hash runs for an address
    that is not here, so the work is the same as for a wrong password. Counting
    the call is deterministic; measuring the clock is not.
    """
    _reset_counters()
    calls = []
    real = hashing.verify_password

    def counting(plain, hashed):
        calls.append(hashed)
        return real(plain, hashed)

    monkeypatch.setattr(auth_router.hashing, "verify_password", counting)

    res = await client.post(
        "/v1/api/auth/token",
        data={"username": "nobody-here@example.com", "password": "whatever-it-is"},
    )

    assert res.status_code == 401, res.text
    assert calls, "no password hash ran for an unknown address, so it answered faster"
    assert calls[0] == auth_router._NO_SUCH_ACCOUNT_HASH
    assert real("whatever-it-is", auth_router._NO_SUCH_ACCOUNT_HASH) is False
