# tests/unit/test_login_throttle.py
"""
Module: Sign-in Throttle
Context: Pod B - Security

The login endpoint used to keep one counter, in process memory, keyed on the
username that was typed. Three things followed from that: one caller could work
through a list of accounts at full speed, five wrong guesses locked a real
person out of their own account, and every username tried left a key behind
that was only removed if that same account later signed in successfully.

These tests pin the behaviour that replaced it.
"""

import time

import pytest

from app.authentication import router as auth_router


@pytest.fixture(autouse=True)
def empty_counters():
    """Each test starts with no history, and leaves none behind."""
    auth_router._failed_login_attempts.clear()
    yield
    auth_router._failed_login_attempts.clear()


async def _login(client, username, password):
    return await client.post(
        "/v1/api/auth/token",
        data={"username": username, "password": password},
    )


@pytest.mark.asyncio
async def test_the_sixth_wrong_password_for_one_account_is_refused(client, test_user):
    for _ in range(auth_router.MAX_ATTEMPTS):
        response = await _login(client, test_user.email, "not-the-password")
        assert response.status_code == 401

    response = await _login(client, test_user.email, "not-the-password")
    assert response.status_code == 429


@pytest.mark.asyncio
async def test_the_right_password_still_works_after_five_wrong_ones(client, test_user):
    """
    A wrong-guess counter must never become a way to keep someone out.

    Anyone who knows an address can guess wrong five times; if that locked the
    account, the counter would be the attack rather than the defence.
    """
    for _ in range(auth_router.MAX_ATTEMPTS):
        await _login(client, test_user.email, "not-the-password")

    response = await _login(client, test_user.email, "SecurePass123!")
    assert response.status_code == 200
    assert response.json().get("access_token")


@pytest.mark.asyncio
async def test_working_through_many_accounts_is_throttled(client):
    """
    Spreading guesses across accounts is what a per-account counter cannot see.

    Every attempt here is a different address, so no account counter ever
    fills; the network counter is what has to stop it.
    """
    codes = []
    for index in range(auth_router.MAX_IP_ATTEMPTS + 3):
        response = await _login(client, f"nobody-{index}@example.com", "wrong")
        codes.append(response.status_code)

    assert codes[: auth_router.MAX_IP_ATTEMPTS].count(401) == auth_router.MAX_IP_ATTEMPTS
    assert codes[-1] == 429, f"expected the network ceiling to bite, got {codes}"


def test_the_counter_map_cannot_grow_without_limit():
    """Unauthenticated traffic must not be able to grow this map forever."""
    now = time.time()
    for index in range(auth_router.MAX_TRACKED_KEYS + 250):
        auth_router._record_failure(("user", f"nobody-{index}@example.com"), now)

    assert len(auth_router._failed_login_attempts) <= auth_router.MAX_TRACKED_KEYS


def test_a_failure_outside_the_window_is_forgotten():
    now = time.time()
    key = ("user", "someone@example.com")

    auth_router._record_failure(key, now - auth_router.LOCKOUT_TIME - 1)
    assert auth_router._recent_failures(key, now) == []
    assert key not in auth_router._failed_login_attempts
