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
daily allowance. The counter is per workspace per business day (IST), next to the AI and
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
from zoneinfo import ZoneInfo
from typing import Optional

from fastapi import HTTPException, status

from app.core.cache import increment_counter_sync
from app.core.config import settings

logger = logging.getLogger(__name__)

KEY_PREFIX = "send:quota"

#: The day this product counts in. A workspace in India asking "how many have I
#: sent today" means their day, not UTC's: at 05:00 IST the UTC day is still
#: yesterday, so a UTC counter gives somebody a fresh allowance in the morning
#: and takes it away in the evening.
BUSINESS_DAY = ZoneInfo("Asia/Kolkata")


def daily_limit() -> int:
    """The configured limit, read per call so a deployment can change it."""
    return int(settings.SEND_DAILY_QUOTA or 0)


def day_key(now: Optional[datetime] = None) -> str:
    """The business day a moment falls in, as YYYY-MM-DD."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:  # a naive value is taken to be UTC, as before
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(BUSINESS_DAY).strftime("%Y-%m-%d")


def quota_key(tenant_id: int, now: Optional[datetime] = None) -> str:
    """One counter per workspace per business day."""
    return f"{KEY_PREFIX}:{tenant_id}:{day_key(now)}"


def seconds_until_reset(now: Optional[datetime] = None) -> int:
    """Seconds until the workspace's allowance comes back, at its own midnight."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    local = current.astimezone(BUSINESS_DAY)
    tomorrow = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1, int((tomorrow - local).total_seconds()) + 60)


def used(tenant_id: int) -> Optional[int]:
    """What this workspace has sent today, or None when it cannot be counted."""
    from app.core.cache import get_counter_sync

    return get_counter_sync(quota_key(tenant_id))


def allowance(tenant_id: int) -> dict:
    """
    What is left of today, in the shape a screen needs to draw it.

    The same numbers the refusal uses, read before anybody presses send, so the
    bar and the refusal can never disagree about how much of the day is gone.
    """
    limit = daily_limit()
    already = used(tenant_id)
    if limit <= 0:
        # No cap configured: the screen says so rather than drawing an empty bar.
        return {
            "limit": 0,
            "used": already or 0,
            "remaining": None,
            "percent_used": None,
            "resets_in_seconds": None,
        }
    spent = already or 0
    remaining = max(0, limit - spent)
    percent = min(100, round(spent * 100 / limit)) if limit else 0
    return {
        "limit": limit,
        "used": spent,
        "remaining": remaining,
        "percent_used": percent,
        "resets_in_seconds": seconds_until_reset(),
    }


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
        # One sentence, and it has to work for one message as well as for a
        # campaign of two thousand: "this campaign would send 1" was how the
        # single-send path read before it called this at all.
        if how_many == 1:
            detail = (
                f"This workspace can send {limit} messages a day and has "
                f"{remaining} left today, so this one was not sent."
            )
        else:
            detail = (
                f"This workspace can send {limit} messages a day and has "
                f"{remaining} left today. This campaign would send {how_many}, "
                "so it was not started."
            )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": str(max(1, seconds_until_reset()))},
        )


def record(tenant_id: int, count: int = 1) -> None:
    """
    Count messages that were actually handed to the provider.

    Called by every path that sends one, not only by campaigns. It was called by
    campaigns alone, so the counter under-counted the day by every single message
    a person sent by hand, and the cap it enforces was a cap on campaigns rather
    than on the workspace's day.
    """
    if daily_limit() <= 0 or count <= 0:
        return
    increment_counter_sync(quota_key(tenant_id), seconds_until_reset(), amount=count)
