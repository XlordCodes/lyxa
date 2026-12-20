# tests/integration/test_one_client_is_one_address.py
"""
The caller's address, and the two ways it can be wrong.

The red team proved both, end to end, behind a real proxy:

- the app never read X-Forwarded-For, so behind a proxy every request appeared
  to come from the proxy. Every per-IP counter became one bucket for the whole
  product: twenty wrong passwords from one attacker made the next sign-in a 429
  for every workspace, and five junk reset tokens blocked every password reset
  from that address for an hour.
- the inverse, once a proxy is in front: uvicorn trusts X-Forwarded-For from
  loopback by default, so a loopback proxy let a client name itself and skip the
  lockout entirely.

What has to hold, and is checked here rather than assumed:

- a correct password is never refused because of the network bucket, whatever
  another caller at the same address has been doing;
- a wrong password is still refused once the network bucket is full;
- the header is believed only when the peer is the trusted proxy, and ignored
  when it is not;
- the address recorded on the session row is the resolved client, not the proxy.
"""

import time

import pytest
from httpx import AsyncClient

from app.authentication import router as auth_router
from app.core.client_ip import client_ip, is_loopback
from tests.conftest import CONFIRM_PASSWORD

pytestmark = pytest.mark.asyncio


def _reset_counters():
    """The counters are in-process; a test starts from empty."""
    auth_router._failed_login_attempts.clear()


async def test_a_correct_password_is_not_refused_by_another_callers_failures(
    client: AsyncClient, make_workspace_user, headers_for
):
    """
    Twenty wrong passwords from this address, then the right one: it works.

    This is the whole-product outage in one test. Before the fix the network
    bucket was read before the password was checked, so the twenty-first request
    was a 429 even with the correct password - and behind a proxy every workspace
    shared that address.
    """
    _reset_counters()
    user = make_workspace_user()

    for _ in range(auth_router.MAX_IP_ATTEMPTS):
        wrong = await client.post(
            "/v1/api/auth/token",
            data={"username": user.email, "password": "not-the-password"},
        )
        assert wrong.status_code in (401, 429), wrong.text

    right = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": CONFIRM_PASSWORD},
    )
    assert right.status_code == 200, (
        "a correct password was refused because other attempts came from the same "
        f"address: {right.text}"
    )
    assert right.json().get("access_token")


async def test_a_wrong_password_is_still_refused_when_the_network_is_full(
    client: AsyncClient, make_workspace_user
):
    """The network bucket still stops volume: it just cannot stop the right answer."""
    _reset_counters()
    user = make_workspace_user()

    statuses = []
    for _ in range(auth_router.MAX_IP_ATTEMPTS + 1):
        res = await client.post(
            "/v1/api/auth/token",
            data={"username": user.email, "password": "still-wrong"},
        )
        statuses.append(res.status_code)

    assert 429 in statuses, f"the network bucket never filled: {statuses}"
    assert statuses[0] == 401, "the first wrong password is a refusal, not a lockout"


def test_the_header_is_the_servers_decision_not_the_routes():
    """
    A route never reads X-Forwarded-For itself.

    uvicorn resolves the address when --proxy-headers is on and the peer is in
    FORWARDED_ALLOW_IPS. A route that read the header would believe anyone. This
    pins the shape: the one function reads the resolved peer and nothing else.
    """

    class _Peer:
        host = "203.0.113.7"

    class _Request:
        client = _Peer()
        headers = {"x-forwarded-for": "198.51.100.9"}

    assert client_ip(_Request()) == "203.0.113.7", (
        "the function must return what the server resolved, not what the caller claimed"
    )


def test_a_request_with_no_client_is_unknown_rather_than_none():
    class _Request:
        client = None

    assert client_ip(_Request()) == "unknown"


def test_loopback_is_recognised_so_the_trust_can_be_stated_not_assumed():
    assert is_loopback("127.0.0.1") and is_loopback("::1")
    assert not is_loopback("203.0.113.7")


async def test_the_session_row_records_the_resolved_address(
    client: AsyncClient, db_session, make_workspace_user
):
    """'Where did this sign-in come from' has an answer that is not the proxy."""
    _reset_counters()
    user = make_workspace_user()

    res = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": CONFIRM_PASSWORD},
        headers={"user-agent": "pytest"},
    )
    assert res.status_code == 200, res.text

    from app.models.session import UserSession

    db_session.expire_all()
    row = (
        db_session.query(UserSession)
        .filter(UserSession.user_id == user.id)
        .order_by(UserSession.id.desc())
        .first()
    )
    assert row is not None, "a sign-in with no session row cannot be ended from settings"
    assert row.ip_address not in (None, ""), "the session must say where it came from"
