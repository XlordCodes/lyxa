"""
The process's Redis client, and the cache and counter helpers built on it.

Two clients, because the two callers cannot share one: the async client serves
requests, the sync client serves Celery workers. Both take their connection
settings from ``redis_kwargs``, so neither can end up talking to Redis with
different credentials or without TLS.

Everything here fails open. A cache that is down returns None and the caller
carries on, because a cache outage must not become a service outage. Where
"could not count" has to be visible it is counted and shown (``/ops/limits``),
rather than logged here and forgotten.
"""

# app/core/cache.py
import asyncio
import gc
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


class _LoopBoundClient:
    """
    One async Redis client per event loop, created on first use.

    A single module-level client binds its connection pool to whichever loop
    first used it. Every later loop - a test, a worker thread, anything that
    starts its own loop - then finds the pool's sockets attached to a loop that
    has closed, and every command fails with "Event loop is closed". In tests
    that shows up as a cache that silently returns nothing; in production it is
    a client that works until the process restarts a loop under it.

    Attribute access goes to the client for the running loop, so every
    ``redis_client.get(...)`` call site keeps working unchanged. Clients whose
    loop has closed are dropped when a new one is made.
    """

    def __init__(self) -> None:
        self._clients: dict = {}

    def _client(self):
        loop = asyncio.get_running_loop()
        client = self._clients.get(loop)
        if client is not None:
            return client
        self._close_dead()
        client = redis.Redis(**redis_kwargs(), decode_responses=True)
        self._clients[loop] = client
        return client

    def _close_dead(self) -> None:
        """
        Close the clients whose loop has gone, then forget them.

        Dropping the reference was not enough: the pool still held open sockets,
        so a suite that starts a loop per test leaked one descriptor per test -
        four open before six sequential loops, ten after. aclose() cannot be
        awaited from here (its loop is closed), so the sockets are closed
        directly; that is the resource that leaks.
        """
        closed = [known for known in self._clients if known.is_closed()]
        for dead in closed:
            client = self._clients.pop(dead)
            pool = getattr(client, "connection_pool", None)
            connections = list(getattr(pool, "_available_connections", []) or [])
            connections += list(getattr(pool, "_in_use_connections", []) or [])
            for connection in connections:
                sock = getattr(connection, "_sock", None)
                if sock is None:
                    continue
                try:
                    sock.close()
                except Exception:  # a socket already closed is not a problem
                    pass
            try:
                pool._available_connections.clear()
                pool._in_use_connections.clear()
            except Exception:
                pass
        if closed:
            # The connection objects hold the sockets, and the loop that would
            # have closed them is gone. Dropping the reference is not enough on
            # its own: measured 4 open descriptors before six sequential loops
            # and 10 after, until a collection ran. A collection here is rare -
            # it only happens when a loop dies under the cache - and it is the
            # only way to give the descriptor back now.
            gc.collect()

    async def aclose(self) -> None:
        """Close the current loop's client, for application shutdown."""
        loop = asyncio.get_running_loop()
        client = self._clients.pop(loop, None)
        if client is not None:
            try:
                await client.aclose()
            except Exception as exc:  # shutdown must not fail on the cache
                logger.warning(f"Redis close error: {exc}")
        self._close_dead()

    def __getattr__(self, name: str):
        return getattr(self._client(), name)


redis_client = _LoopBoundClient()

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


def increment_counter_sync(key: str, expire_seconds: int, amount: int = 1) -> Optional[int]:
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
        # incr for the ordinary case, so a client that only implements the one
        # command (and every test double written for it) keeps working.
        value = _sync_client.incr(key) if amount == 1 else _sync_client.incrby(key, amount)
        if value == amount:
            _sync_client.expire(key, expire_seconds)
        return int(value)
    except Exception as e:
        logger.error(f"Redis INCR error (sync): {e}")
        return None


def get_counter_sync(key: str) -> Optional[int]:
    """
    Read a counter without counting anything.

    A missing key is zero: nothing has been counted yet today. Redis being
    unavailable is None, which every caller treats as "cannot count, allow".
    """
    global _sync_client
    try:
        if _sync_client is None:
            import redis as sync_redis
            _sync_client = sync_redis.Redis(
                **redis_kwargs(),
                decode_responses=True,
            )
        value = _sync_client.get(key)
        return int(value) if value is not None else 0
    except Exception as e:
        logger.error(f"Redis GET error (sync): {e}")
        return None


def decrement_counter_sync(key: str, floor: int = 0, amount: int = 1) -> Optional[int]:
    """
    Give counts back, never below the floor.

    Used when something was counted and then did not happen: a reservation that
    was refused, or a campaign whose messages never left. Best effort like the
    rest: None means Redis is unavailable and the caller carries on.

    `amount` exists so a campaign of a thousand held messages is one round trip
    rather than a thousand.
    """
    global _sync_client
    try:
        if _sync_client is None:
            import redis as sync_redis
            _sync_client = sync_redis.Redis(
                **redis_kwargs(),
                decode_responses=True,
            )
        value = _sync_client.decr(key) if amount == 1 else _sync_client.decrby(key, amount)
        if value < floor:
            _sync_client.set(key, floor, keepttl=True)
            return floor
        return int(value)
    except Exception as e:
        logger.error(f"Redis DECR error (sync): {e}")
        return None
