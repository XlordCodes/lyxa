# app/services/send_throttle.py
"""
Module: Send Throttle
Context: Pod C - Integrations

One account cannot flood one customer.

The other limits in this product are per workspace: how much AI, how many
exports. This one is per conversation, because the damage is not to the platform
or to the bill - it is to the person holding the phone. A loop, a stuck worker or
an impatient hand should not be able to send forty messages to one customer in a
minute, and Meta's own spam signals would punish the workspace's number for it.

The counter is per workspace and per number, in a short rolling window, in Redis
beside the other counters. Same two calls as the rest:

- **Redis down means allow**, and the failure is logged: a throttle that stops
  every send when a cache blips is worse than the flood it guards against.
- **Zero disables it** for a deployment that wants the old behaviour.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status

from app.core.cache import increment_counter_sync
from app.core.config import settings
from app.core.phones import normalise_phone

logger = logging.getLogger(__name__)

KEY_PREFIX = "send:throttle"


def per_minute_limit() -> int:
    """Messages one workspace may send to one number in a minute."""
    return int(settings.WHATSAPP_PER_CONTACT_PER_MINUTE or 0)


def window_key(tenant_id: int, to_number: str, now: Optional[datetime] = None) -> str:
    """
    One counter per workspace, per number, per minute.

    The number is normalised first so "+91 90000 00001" and "+919000000001" are
    one conversation rather than two budgets.
    """
    number = normalise_phone(to_number) or (to_number or "").strip()
    minute = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M")
    return f"{KEY_PREFIX}:{tenant_id}:{number}:{minute}"


def seconds_until_reset(now: Optional[datetime] = None) -> int:
    """Seconds until the per-minute window opens again, plus a small margin."""
    current = now or datetime.now(timezone.utc)
    next_minute = (current + timedelta(minutes=1)).replace(second=0, microsecond=0)
    return int((next_minute - current).total_seconds()) + 5


def check(tenant_id: int, to_number: str) -> None:
    """
    Count one message to this number, or refuse with a 429 that says when.

    Called before the provider call, after consent and the window: a message
    that would be refused anyway should not spend the person's budget.
    """
    limit = per_minute_limit()
    if limit <= 0 or not to_number:
        return

    used = increment_counter_sync(window_key(tenant_id, to_number), seconds_until_reset())
    if used is None:
        logger.warning(
            "Send throttle counter unavailable; allowing a send to %s from tenant %s.",
            to_number,
            tenant_id,
        )
        return

    if used > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"This number has received {limit} messages from this workspace in the last "
                "minute. Wait a moment before sending again."
            ),
            headers={"Retry-After": str(max(1, seconds_until_reset()))},
        )
