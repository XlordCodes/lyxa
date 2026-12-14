# app/services/dashboard_cache.py
"""
The dashboard's numbers, kept for a minute.

Opening the dashboard runs six counting queries. That is fine once and wasteful
when a workspace has ten tabs open on a screen that refreshes, and the counts do
not change meaningfully inside a minute.

The cache is per process, not shared: each worker keeps its own copy, so two
workers compute the same number once each per minute rather than once per
request. That is deliberate - it needs no Redis, it cannot serve one workspace's
numbers to another (the key is the tenant id and the value never leaves this
process), and a worker restart simply starts cold.
"""

import logging
import threading
import time
from typing import Callable, Dict, Optional, Tuple, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

#: How long a computed dashboard stays usable. Short enough that a person who
#: adds a contact and reloads sees it, long enough that a burst of reloads costs
#: one set of queries.
TTL_SECONDS = 60

_cache: Dict[int, Tuple[float, object]] = {}
_lock = threading.Lock()


def cached(tenant_id: int, compute: Callable[[], T], *, ttl: int = TTL_SECONDS) -> T:
    """
    The cached value for this workspace, or the result of computing it.

    A compute that raises is not cached: the next request tries again rather than
    being served the failure for a minute.
    """
    now = time.monotonic()
    with _lock:
        entry: Optional[Tuple[float, object]] = _cache.get(tenant_id)
        if entry is not None and entry[0] > now:
            return entry[1]  # type: ignore[return-value]

    value = compute()

    with _lock:
        _cache[tenant_id] = (now + ttl, value)
    return value


def forget(tenant_id: int) -> None:
    """Drop this workspace's entry, for a caller that has just changed a number."""
    with _lock:
        _cache.pop(tenant_id, None)


def clear() -> None:
    """Drop everything. Used between tests, and after a tenant is deleted."""
    with _lock:
        _cache.clear()
