# app/services/ai_quota.py
"""
Module: AI Quota
Context: Pod C - AI Access

The OpenAI key in settings is the platform's: every workspace spends it. This
caps how much of it one workspace can spend in a day, so a single tenant cannot
drain the key for everyone else.

What it is not: billing. There is no per-token accounting, no plan, no invoice.
It is a counter per workspace per UTC day, and a 429 when the counter runs out.

Two entry points, because the platform key is used from both stacks:

- ``consume`` for routes and synchronous services
- ``consume_async`` for async routes, so the Redis round trip does not block the
  event loop

Both raise ``AIQuotaExceeded``. Callers turn that into a 429 (routes) or a log
and a skip (workers).

Deliberate choices:

- **Redis down means allow.** A limiter that takes the AI features offline when
  the cache blips is worse than the risk it guards against. The failure is
  logged.
- **No tenant means no metering.** Callers that cannot name a workspace are not
  counted, because there is nothing to count them against. Every call site that
  can pass a tenant does.
- **Quota 0 disables the limiter** for deployments that want the old behaviour.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.core.cache import increment_counter, increment_counter_sync
from app.core.config import settings

logger = logging.getLogger(__name__)

KEY_PREFIX = "ai:quota"


class AIQuotaExceeded(Exception):
    """The workspace has spent its AI calls for the day."""

    def __init__(self, tenant_id: int, limit: int, resets_at: datetime):
        self.tenant_id = tenant_id
        self.limit = limit
        self.resets_at = resets_at
        self.retry_after = max(
            1, int((resets_at - datetime.now(timezone.utc)).total_seconds())
        )
        super().__init__(
            f"Workspace {tenant_id} has used its {limit} AI calls for today. "
            f"The limit resets at {resets_at.isoformat()}."
        )


def daily_limit() -> int:
    """The configured limit, read per call so a deployment can change it."""
    return int(settings.AI_DAILY_REQUEST_QUOTA)


def quota_key(tenant_id: int, now: Optional[datetime] = None) -> str:
    """One counter per workspace per UTC day."""
    day = (now or datetime.now(timezone.utc)).date().isoformat()
    return f"{KEY_PREFIX}:{tenant_id}:{day}"


def seconds_until_reset(now: Optional[datetime] = None) -> int:
    """
    Seconds until the counter rolls over.

    The expiry is a little past midnight rather than exactly on it, so a request
    arriving in the same second as the rollover cannot see a key that expired
    between the increment and the expiry call.
    """
    current = now or datetime.now(timezone.utc)
    tomorrow = datetime.combine(
        (current + timedelta(days=1)).date(), datetime.min.time(), tzinfo=timezone.utc
    )
    return int((tomorrow - current).total_seconds()) + 60


def _check(tenant_id: Optional[int], used: Optional[int]) -> None:
    limit = daily_limit()
    if limit <= 0 or tenant_id is None:
        return
    if used is None:
        # Redis is unavailable. Allow, and say so.
        logger.warning(
            "AI quota counter unavailable; allowing the call for tenant %s.", tenant_id
        )
        return
    if used > limit:
        raise AIQuotaExceeded(tenant_id, limit, datetime.now(timezone.utc) + timedelta(
            seconds=seconds_until_reset()
        ))


def consume(tenant_id: Optional[int], amount: int = 1) -> None:
    """
    Count one AI call against the workspace, or raise AIQuotaExceeded.

    Call this immediately before the provider call: it counts attempts, not
    successes, so a provider error does not hand the workspace a free call.
    """
    if daily_limit() <= 0 or tenant_id is None:
        return

    used = None
    for _ in range(amount):
        used = increment_counter_sync(quota_key(tenant_id), seconds_until_reset())
    _check(tenant_id, used)


async def consume_async(tenant_id: Optional[int], amount: int = 1) -> None:
    """The async counterpart, for routes."""
    if daily_limit() <= 0 or tenant_id is None:
        return

    used = None
    for _ in range(amount):
        used = await increment_counter(quota_key(tenant_id), seconds_until_reset())
    _check(tenant_id, used)
