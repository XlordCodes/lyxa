# tests/unit/test_inbound_limit.py
"""
A stranger cannot make a workspace do unbounded work.

The webhook's signature proves Meta sent the message. It says nothing about the
sender, so the ceiling is per sender per workspace per hour. Redis down allows
with a log line rather than dropping a real customer's message, and zero
disables the limit.
"""

import pytest

from app.services import inbound_limit

pytestmark = pytest.mark.asyncio


@pytest.fixture
def counters(monkeypatch):
    """A counter that lives in a dict, with the same contract as the real one."""
    store: dict[str, int] = {}

    async def fake_increment(key: str, expire_seconds: int):
        store[key] = store.get(key, 0) + 1
        return store[key]

    monkeypatch.setattr(inbound_limit, "increment_counter", fake_increment)
    return store


async def test_the_ceiling_is_per_sender_per_workspace(counters):
    allowed = [await inbound_limit.allow(1, "+919000000001", quota=3) for _ in range(3)]
    assert allowed == [True, True, True]
    assert await inbound_limit.allow(1, "+919000000001", quota=3) is False

    # A different sender is unaffected, and so is the same sender elsewhere.
    assert await inbound_limit.allow(1, "+919000000002", quota=3) is True
    assert await inbound_limit.allow(2, "+919000000001", quota=3) is True


async def test_the_window_key_is_one_per_workspace_per_hour():
    key = inbound_limit.window_key(7, "+919444285541")
    assert key.startswith("inbound:limit:7:+919444285541:")
    assert inbound_limit.window_key(7, "+919444285541") == key


async def test_a_zero_quota_disables_the_ceiling(counters):
    for _ in range(50):
        assert await inbound_limit.allow(1, "+919000000001", quota=0) is True
    assert counters == {}


async def test_redis_being_down_allows_the_message(monkeypatch):
    async def broken(key: str, expire_seconds: int):
        return None

    monkeypatch.setattr(inbound_limit, "increment_counter", broken)
    assert await inbound_limit.allow(1, "+919000000001", quota=1) is True
    assert await inbound_limit.allow(1, "+919000000001", quota=1) is True


async def test_the_default_quota_is_a_conversation_not_a_script(counters, monkeypatch):
    monkeypatch.setattr(inbound_limit.settings, "INBOUND_HOURLY_QUOTA", 60)
    allowed = sum([await inbound_limit.allow(1, "+919000000009") for _ in range(61)])
    assert allowed == 60
