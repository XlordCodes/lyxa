# app/core/cache.py
import json
import logging
from typing import Optional, Any
import redis.asyncio as redis
from app.core.config import settings

logger = logging.getLogger(__name__)

# Initialize Redis Client
# We use the service name "redis" from docker-compose
def redis_kwargs() -> dict:
    """
    How to reach Redis, from settings.

    One function so the async client, the sync client and Celery cannot end up
    talking to Redis with different credentials - which shows up as one of them
    silently failing while the others work.
    """
    kwargs = {
        "host": settings.REDIS_HOST,
        "port": settings.REDIS_PORT,
        "db": settings.REDIS_DB,
        # A hung Redis must not become a hung request. Without these, a socket
        # that never answers holds the worker until the client gives up, which
        # is how a cache outage turns into a whole-service outage.
        "socket_timeout": settings.REDIS_SOCKET_TIMEOUT_SECONDS,
        "socket_connect_timeout": settings.REDIS_SOCKET_TIMEOUT_SECONDS,
        "socket_keepalive": True,
        "health_check_interval": 30,
    }
    if settings.REDIS_PASSWORD:
        kwargs["password"] = settings.REDIS_PASSWORD
    if settings.REDIS_SSL:
        kwargs["ssl"] = True
    return kwargs


redis_client = redis.Redis(
    **redis_kwargs(),
    decode_responses=True # Automatically decode bytes to strings
)

async def get_cache(key: str) -> Optional[Any]:
    """Retrieve data from Redis by key."""
    try:
        data = await redis_client.get(key)
        if data:
            return json.loads(data)
        return None
    except Exception as e:
        logger.error(f"Redis GET error: {e}")
        return None

async def set_cache(key: str, data: Any, expire: int = 60):
    """
    Store data in Redis.
    expire: Time in seconds (default 60s).
    """
    try:
        await redis_client.set(key, json.dumps(data), ex=expire)
    except Exception as e:
        logger.error(f"Redis SET error: {e}")

async def invalidate_cache(pattern: str):
    """Delete keys matching a pattern (e.g., 'contacts:*')."""
    try:
        keys = await redis_client.keys(pattern)
        if keys:
            await redis_client.delete(*keys)
    except Exception as e:
        logger.error(f"Redis DELETE error: {e}")


async def increment_counter(key: str, expire_seconds: int) -> Optional[int]:
    """
    Increment a counter and return its new value, starting the expiry on the
    first increment.

    Returns None when Redis is unavailable, so the caller decides what a missing
    counter means. The expiry is set only when the key is created, so a busy
    counter does not keep pushing its own window forward.
    """
    try:
        value = await redis_client.incr(key)
        if value == 1:
            await redis_client.expire(key, expire_seconds)
        return int(value)
    except Exception as e:
        logger.error(f"Redis INCR error: {e}")
        return None


_sync_client = None


def increment_counter_sync(key: str, expire_seconds: int) -> Optional[int]:
    """
    The same counter for Celery workers and other synchronous callers.

    A separate client because the async one above cannot be used from a sync
    stack. Same contract: the new value, or None when Redis is unavailable.
    """
    global _sync_client
    try:
        if _sync_client is None:
            import redis as sync_redis
            _sync_client = sync_redis.Redis(
                **redis_kwargs(),
                decode_responses=True,
            )
        value = _sync_client.incr(key)
        if value == 1:
            _sync_client.expire(key, expire_seconds)
        return int(value)
    except Exception as e:
        logger.error(f"Redis INCR error (sync): {e}")
        return None
