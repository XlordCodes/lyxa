# tests/unit/test_public_rate_limit.py
"""
The ceiling on the routes anybody can call.

These tests do not need Redis: the counter is replaced with a real one that
lives in a dict, so the thing under test is the rule - count, then refuse past
the ceiling, and allow when nothing can be counted - not the cache.
"""

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.services import public_rate_limit

@pytest.fixture
def counter(monkeypatch):
    """
    A working counter in memory, and a record of what was asked for.

    Returns the dict the counter reads and writes, so a test can assert the
    count itself, not that a function was called.
    """
    counts: dict[str, int] = {}

    async def _increment(key: str, expire_seconds: int):
        counts[key] = counts.get(key, 0) + 1
        return counts[key]

    monkeypatch.setattr(public_rate_limit, "increment_counter", _increment)
    return counts


def test_the_window_is_one_hour_for_one_scope_and_one_value():
    """
    Same hour, same scope, same value is one window; a different value is not.

    If the window were not per value, one busy network would use up everybody
    else's budget.
    """
    key = public_rate_limit.window_key("email", "Person@Example.com")
    assert key.startswith("public:limit:email:person@example.com:")
    assert public_rate_limit.window_key("email", "person@example.com") == key
    assert public_rate_limit.window_key("ip", "person@example.com") != key
    assert public_rate_limit.window_key("email", "other@example.com") != key


@pytest.mark.asyncio
async def test_up_to_the_ceiling_is_allowed_and_past_it_is_a_429(counter):
    """The ceiling is inclusive, and the answer past it says when to come back."""
    for _ in range(3):
        await public_rate_limit.check("ip", "203.0.113.7", limit=3)

    with pytest.raises(HTTPException) as refused:
        await public_rate_limit.check("ip", "203.0.113.7", limit=3)

    assert refused.value.status_code == 429
    assert refused.value.headers["Retry-After"] == "3600"


@pytest.mark.asyncio
async def test_redis_down_allows_rather_than_refusing(monkeypatch):
    """
    A cache that cannot count must not lock people out of their own account.

    Redis missing means the limit is not enforced; the request goes through and
    the log line is the alarm.
    """

    asked: list[str] = []

    async def _nothing(key: str, expire_seconds: int):
        asked.append(key)
        return None

    monkeypatch.setattr(public_rate_limit, "increment_counter", _nothing)
    before = public_rate_limit.unavailable_report()["events"]

    # Under the ceiling and well past it: with nothing able to count, every one of
    # them is allowed. Asserting "nothing raised" would also pass if the limiter
    # were still counting and simply had room, or if the patch missed its target
    # and the real cache answered, so the count and the outcome are the assertion.
    for _ in range(4):
        await public_rate_limit.check("ip", "203.0.113.7", limit=1)

    assert len(asked) == 4, (
        "the replaced counter was never called, so this proves nothing about a "
        f"cache that is down (calls: {len(asked)})"
    )
    report = public_rate_limit.unavailable_report()
    assert report["events"] == before + 4, "the limiter allowed requests it could not count in silence"
    assert report["last"] is not None


@pytest.mark.asyncio
async def test_zero_turns_the_limit_off_without_counting(counter, monkeypatch):
    """Zero is the documented way to disable it, and it does not spend a count."""
    monkeypatch.setattr(settings, "PUBLIC_HOURLY_QUOTA", 0)
    for _ in range(5):
        await public_rate_limit.check("ip", "203.0.113.7")
    assert counter == {}
