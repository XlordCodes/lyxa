# tests/unit/test_cache_mock.py
"""
The cache's contract, checked through a fake Redis that actually stores things.

These used to assert that a mock had been called: "redis.get was called once"
passes whether or not get_cache parses the value, and passes just as well if the
function is replaced by `return None`. Each test here now fails if the code under
it is removed, because it checks what came back rather than who was spoken to.

The fake client is deliberately a small object with the four methods the module
uses, not a Mock: a store that remembers what was written is what makes "write
then read" an assertion about the cache rather than about a call log.
"""

import json

import pytest

from app.core import cache

pytestmark = pytest.mark.asyncio


class FakeRedis:
    """Enough of a Redis for the cache module: get, set, keys, delete, incr, expire."""

    def __init__(self):
        self.store = {}
        self.expiries = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value
        if ex is not None:
            self.expiries[key] = ex

    async def keys(self, pattern):
        prefix = pattern.rstrip("*")
        return [key for key in self.store if key.startswith(prefix)]

    async def delete(self, *keys):
        for key in keys:
            self.store.pop(key, None)

    async def incr(self, key):
        self.store[key] = str(int(self.store.get(key, "0")) + 1)
        return int(self.store[key])

    async def expire(self, key, seconds):
        self.expiries[key] = seconds


class BrokenRedis(FakeRedis):
    """A cache that is up but answers every call with an error."""

    async def get(self, key):
        raise ConnectionError("redis is down")

    async def set(self, key, value, ex=None):
        raise ConnectionError("redis is down")


@pytest.fixture
def fake_redis(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr(cache, "redis_client", client)
    return client


async def test_a_value_written_to_the_cache_reads_back(fake_redis):
    await cache.set_cache("greeting", {"status": "cached_success"}, expire=30)

    assert await cache.get_cache("greeting") == {"status": "cached_success"}
    # The expiry the caller asked for is the one the cache was given.
    assert fake_redis.expiries["greeting"] == 30


async def test_a_key_that_was_never_written_reads_as_nothing(fake_redis):
    assert await cache.get_cache("missing_key") is None


async def test_a_broken_cache_logs_and_still_answers(monkeypatch, caplog):
    monkeypatch.setattr(cache, "redis_client", BrokenRedis())

    with caplog.at_level("ERROR", logger=cache.logger.name):
        await cache.set_cache("key", {"anything": True})
        assert await cache.get_cache("key") is None

    # A cache that cannot answer must not take the request with it, and the
    # reason has to reach the log or nobody can tell an outage from a miss.
    assert "Redis SET error" in caplog.text
    assert "Redis GET error" in caplog.text


async def test_a_stored_value_is_json_not_a_repr(fake_redis):
    """
    What is stored has to be JSON, because a second process with a different
    object graph is what reads it back.
    """
    await cache.set_cache("contact", {"id": 7, "name": "Asha"})

    assert json.loads(fake_redis.store["contact"]) == {"id": 7, "name": "Asha"}
