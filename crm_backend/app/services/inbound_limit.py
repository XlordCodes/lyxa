# app/services/inbound_limit.py
"""
A ceiling on what one stranger can make a workspace do.

The inbound WhatsApp webhook is authenticated by signature, which proves Meta
sent it. It does not say the sender is anybody: anyone with a phone can message
a workspace's number, and every message used to create or touch a contact, store
a row and fan out a notification. Two hundred messages from a fresh number was
two hundred of those.

Same two rules as every other counter here: Redis down means allow with a log
line, and zero disables the limit.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from app.core.cache import increment_counter
from app.core.config import settings

logger = logging.getLogger(__name__)

KEY_PREFIX = "inbound:limit"

#: How long one sender's window lasts. An hour, because a person having a
#: conversation sends a handful of messages and a script sends hundreds.
WINDOW_SECONDS = 3600


def hourly_quota() -> int:
    """How many messages one sender may put into one workspace in an hour."""
    return int(settings.INBOUND_HOURLY_QUOTA or 0)


def window_key(tenant_id: int, sender: str, now: Optional[datetime] = None) -> str:
    hour = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H")
    return f"{KEY_PREFIX}:{tenant_id}:{sender}:{hour}"


async def allow(tenant_id: int, sender: str, *, quota: Optional[int] = None) -> bool:
    """
    Count one inbound message from this sender and say whether to keep it.

    False means: do not store it, do not touch a contact, do not notify anybody.
    The caller still answers Meta with 200, because a retry would only repeat the
    same refusal.
    """
    limit = hourly_quota() if quota is None else quota
    if limit <= 0:
        return True

    counted = await increment_counter(window_key(tenant_id, sender), WINDOW_SECONDS)
    if counted is None:
        # Redis is down. Refusing here would drop real customers' messages to
        # punish a hypothetical script, so it allows and says so.
        logger.warning(
            "Inbound rate limit could not count for workspace %s; allowing the message.",
            tenant_id,
        )
        return True

    if counted > limit:
        if counted == limit + 1:
            logger.warning(
                "Workspace %s is over its inbound limit for one sender; further messages "
                "from them are dropped until the hour turns.",
                tenant_id,
            )
        return False
    return True
