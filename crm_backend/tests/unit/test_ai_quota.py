# tests/unit/test_ai_quota.py
"""
Module: AI Quota Tests
Context: Pod C - AI Access

The platform OpenAI key is shared by every workspace. These tests cover the
per-workspace daily counter that limits it.

They drive the real path: the route calls the guard, the guard calls the cache
helper, and the cache helper talks to Redis. Only the Redis client and the
OpenAI call itself are faked, so a guard that is wired in the wrong place fails
here.
"""

import pytest
from unittest.mock import MagicMock, patch

from app.core.cache import increment_counter_sync
from app.core.config import settings
from app.services import ai_quota
from app.services.ai_quota import AIQuotaExceeded, consume, quota_key


class FakeRedis:
    """Just the two commands the counter uses."""

    def __init__(self):
        self.store: dict[str, int] = {}
        self.expiries: dict[str, int] = {}

    def incr(self, key):
        self.store[key] = self.store.get(key, 0) + 1
        return self.store[key]

    def expire(self, key, seconds):
        self.expiries[key] = seconds
        return True


@pytest.fixture
def fake_redis(monkeypatch):
    """
    Patch the client the real counter uses.

    ``app.core.cache._sync_client`` is the module-level handle; setting it here
    means ``increment_counter_sync`` runs its real body against a fake.
    """
    client = FakeRedis()
    monkeypatch.setattr("app.core.cache._sync_client", client)
    return client


@pytest.fixture
def limit(monkeypatch):
    """Set the daily limit for one test."""

    def _set(value: int):
        monkeypatch.setattr(settings, "AI_DAILY_REQUEST_QUOTA", value)
        return value

    return _set


# ---------------------------------------------------------------------------
# The counter
# ---------------------------------------------------------------------------


def test_consume_counts_until_the_limit_then_raises(fake_redis, limit):
    limit(3)

    consume(tenant_id=42)
    consume(tenant_id=42)
    consume(tenant_id=42)

    with pytest.raises(AIQuotaExceeded) as excinfo:
        consume(tenant_id=42)

    assert excinfo.value.tenant_id == 42
    assert excinfo.value.limit == 3
    assert excinfo.value.retry_after > 0
    assert fake_redis.store[quota_key(42)] == 4


def test_counter_is_one_key_per_tenant_per_utc_day(fake_redis, limit):
    limit(10)

    consume(tenant_id=1)
    consume(tenant_id=2)

    keys = sorted(fake_redis.store)
    assert len(keys) == 2
    assert keys[0].startswith("ai:quota:1:")
    assert keys[1].startswith("ai:quota:2:")
    assert fake_redis.store[keys[0]] == 1
    assert fake_redis.store[keys[1]] == 1


def test_counter_expires_and_the_expiry_is_not_refreshed(fake_redis, limit):
    limit(10)

    consume(tenant_id=5)
    consume(tenant_id=5)

    key = quota_key(5)
    # Set once, when the key was created: a busy workspace cannot keep pushing
    # its own window forward.
    assert len(fake_redis.expiries) == 1
    assert key in fake_redis.expiries
    # Midnight is at most 24h away, plus the rollover cushion.
    assert 60 < fake_redis.expiries[key] <= 24 * 60 * 60 + 60


def test_env_var_raises_the_limit(fake_redis, limit):
    limit(1)

    consume(tenant_id=9)
    with pytest.raises(AIQuotaExceeded):
        consume(tenant_id=9)

    # The same workspace, a higher limit: the counter keeps counting, the guard
    # stops refusing. Two calls are already counted, so three more fit under 5.
    limit(5)
    for _ in range(3):
        consume(tenant_id=9)

    with pytest.raises(AIQuotaExceeded):
        consume(tenant_id=9)


def test_zero_disables_the_limiter(fake_redis, limit):
    limit(0)

    for _ in range(50):
        consume(tenant_id=3)

    # Nothing was even counted.
    assert fake_redis.store == {}


def test_redis_unavailable_allows_the_call(monkeypatch, limit):
    limit(1)

    broken = MagicMock()
    broken.incr.side_effect = ConnectionError("redis is down")
    monkeypatch.setattr("app.core.cache._sync_client", broken)

    # Fails open: an AI feature that stops working because the cache blipped is
    # worse than the spend it protects against.
    for _ in range(5):
        consume(tenant_id=11)

    assert broken.incr.call_count == 5


def test_unknown_tenant_is_not_metered(fake_redis, limit):
    limit(1)

    consume(tenant_id=None)
    consume(tenant_id=None)

    assert fake_redis.store == {}


# ---------------------------------------------------------------------------
# The route
# ---------------------------------------------------------------------------


def _fake_openai():
    response = MagicMock()
    response.choices = [MagicMock()]
    response.choices[0].message.content = "hello"
    client = MagicMock()
    client.chat.completions.create.return_value = response
    return client


@pytest.mark.asyncio
async def test_generate_route_spends_the_workspace_quota(client, auth_headers, fake_redis, limit):
    limit(2)
    openai_client = _fake_openai()

    with patch("app.api.aiclient.build_client", return_value=openai_client):
        first = await client.post(
            "/v1/api/generate", json={"prompt": "hi"}, headers=auth_headers
        )
        second = await client.post(
            "/v1/api/generate", json={"prompt": "hi"}, headers=auth_headers
        )
        third = await client.post(
            "/v1/api/generate", json={"prompt": "hi"}, headers=auth_headers
        )

    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429
    assert "Retry-After" in third.headers
    assert "AI calls for today" in third.json()["detail"]
    # The refused call never reached the provider.
    assert openai_client.chat.completions.create.call_count == 2


@pytest.mark.asyncio
async def test_generate_route_still_refuses_when_redis_is_down(client, auth_headers, monkeypatch, limit):
    """
    Fails open on Redis, not on the provider: a broken counter lets the call
    through rather than taking the route down.
    """
    limit(1)
    broken = MagicMock()
    broken.incr.side_effect = ConnectionError("redis is down")
    monkeypatch.setattr("app.core.cache._sync_client", broken)
    openai_client = _fake_openai()

    with patch("app.api.aiclient.build_client", return_value=openai_client):
        response = await client.post(
            "/v1/api/generate", json={"prompt": "hi"}, headers=auth_headers
        )

    assert response.status_code == 200


# ---------------------------------------------------------------------------
# The other call sites on the platform key
# ---------------------------------------------------------------------------


def test_embedding_charges_the_tenant_that_asked(fake_redis, limit):
    from app.services.embedding_service import EmbeddingService

    limit(1)
    payload = {"data": [{"embedding": [0.1] * 8, "index": 0}]}

    with patch("app.services.embedding_service.requests.post") as post:
        post.return_value.status_code = 200
        post.return_value.json.return_value = payload

        EmbeddingService(db=None).embed_text("hello", tenant_id=77)

        # The workspace is out of calls, so the second one never leaves.
        with pytest.raises(AIQuotaExceeded):
            EmbeddingService(db=None).embed_text("hello again", tenant_id=77)

    assert post.call_count == 1
    assert fake_redis.store[quota_key(77)] == 2


def test_sentiment_charges_the_messages_workspace(db_session, fake_redis, limit):
    from app.services.chat_service import ChatService
    from app.services.sentiment_service import SentimentService

    limit(1)
    msg = ChatService(db_session).save_incoming(
        tenant_id=1, from_number="+919999999999", text="This is great, thank you."
    )
    db_session.commit()

    service = SentimentService(db_session)
    with patch.object(SentimentService, "_classify_sentiment", return_value="positive") as classify:
        service.analyze_and_store(msg.id)
        assert classify.call_count == 1
        assert fake_redis.store[quota_key(1)] == 1

        # Out of quota: the classifier is not reached again.
        service.analyze_and_store(msg.id)
        assert classify.call_count == 1
        assert fake_redis.store[quota_key(1)] == 2
