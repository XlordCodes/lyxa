# app/services/send_quota.py
"""
Module: Send Quota
Context: How many messages a workspace may send in a day

Every other limit in the product protects the workspace from someone else. This
one protects the workspace from itself, and from a number that gets restricted.

A WhatsApp number that sends far more than it usually does, or that sends to
people who did not ask, is the pattern Meta's quality rating reacts to. A
workspace that imports a list and blasts it can lose the number, and that is the
one asset in this product that cannot be replaced by trying again.

So a campaign is refused before it starts if the workspace would go past its
daily allowance. The counter is per workspace per UTC day, next to the AI and
export budgets, because it is the same kind of thing: a shared allowance rather
than a per-person one.

Deliberate choices, matching the other guards:

- **Redis down means allow.** A campaign that fails because a cache blipped is
  worse than the risk this guards against. The failure is logged.
- **Quota 0 disables the limit** for deployments that want no cap.
- **Refuse at creation, not mid-send.** A campaign that starts and then stops
  halfway leaves a workspace with a half-sent message and no way to explain it.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status

from app.core.cache import increment_counter_sync
from app.core.config import settings

logger = logging.getLogger(__name__)

KEY_PREFIX = "send:quota"


def daily_limit() -> int:
    """The configured limit, read per call so a deployment can change it."""
    return int(settings.SEND_DAILY_QUOTA or 0)


def quota_key(tenant_id: int, now: Optional[datetime] = None) -> str:
    """One counter per workspace per UTC day."""
    day = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
    return f"{KEY_PREFIX}:{tenant_id}:{day}"


def seconds_until_reset(now: Optional[datetime] = None) -> int:
    current = now or datetime.now(timezone.utc)
    tomorrow = (current + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int((tomorrow - current).total_seconds()) + 60


def used(tenant_id: int) -> Optional[int]:
    """What this workspace has sent today, or None when it cannot be counted."""
    from app.core.cache import get_counter_sync

    return get_counter_sync(quota_key(tenant_id))


def check(tenant_id: int, how_many: int) -> None:
    """
    Refuse a campaign that would take the workspace past its day.

    Called before the job row is written, so a refused campaign leaves nothing
    behind and the person sees one sentence instead of a half-built job.
    """
    limit = daily_limit()
    if limit <= 0:
        return

    already = used(tenant_id)
    if already is None:
        logger.warning(
            "Send quota unavailable; allowing a campaign of %s for tenant %s.",
            how_many,
            tenant_id,
        )
        return

    if already + how_many > limit:
        remaining = max(0, limit - already)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"This workspace can send {limit} messages a day and has "
                f"{remaining} left today. This campaign would send {how_many}. "
                "Send fewer, or continue tomorrow."
            ),
            headers={"Retry-After": str(max(1, seconds_until_reset()))},
        )


def record(tenant_id: int, count: int = 1) -> None:
    """Count messages that were actually handed to the provider."""
    if daily_limit() <= 0 or count <= 0:
        return
    increment_counter_sync(quota_key(tenant_id), seconds_until_reset(), amount=count)
