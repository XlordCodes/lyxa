# app/services/public_rate_limit.py
"""
A ceiling for the endpoints anybody can call.

Login has its own counters in process memory, because it is the one route where
a wrong answer is the point. The password-reset routes are the other kind: they
are public, they do work on behalf of whoever asks (a database write and an
email), and doing that work for free on demand is how a small product gets used
to send mail at somebody else's address.

Same two rules as every other counter in this product: Redis down means allow
with a log line, and zero disables the limit.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException, status

from app.core.cache import increment_counter, invalidate_cache
from app.core.config import settings

logger = logging.getLogger(__name__)

KEY_PREFIX = "public:limit"


def hourly_limit() -> int:
    """How many of these one network, or one account, may ask for in an hour."""
    return int(settings.PUBLIC_HOURLY_QUOTA or 0)


def window_key(scope: str, value: str, now: Optional[datetime] = None) -> str:
    hour = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H")
    return f"{KEY_PREFIX}:{scope}:{value.lower()}:{hour}"


def attempt_limit() -> int:
    """How many wrong reset links one network may try in an hour."""
    return int(settings.RESET_ATTEMPT_QUOTA or 0)


async def check(scope: str, value: str, *, limit: Optional[int] = None) -> None:
    """
    Count one use and refuse past the ceiling.

    ``scope`` is what is being counted ("ip" or "email"), ``value`` is who.
    """
    await _count(scope, value, hourly_limit() if limit is None else limit)


async def check_attempt(scope: str, value: str, *, limit: Optional[int] = None) -> None:
    """
    Count one attempt at a secret and refuse past the smaller ceiling.

    Separate from :func:`check` because it answers a different question: not
    "how much mail may this network cause" but "how many guesses does this
    network get". A caller who has spent the request quota has done no harm
    yet; a caller on their sixth wrong reset link is guessing.
    """
    await _count(scope, value, attempt_limit() if limit is None else limit)


async def clear(scope: str, value: str) -> None:
    """
    Forget what this caller has spent, after an attempt that worked.

    A person who mistypes their link twice and then opens the right one should
    not carry those two against the ceiling for the rest of the hour.
    """
    if not value:
        return
    await invalidate_cache(window_key(scope, value))


async def _count(scope: str, value: str, ceiling: int) -> None:
    if ceiling <= 0 or not value:
        return

    used = await increment_counter(window_key(scope, value), 3600)
    if used is None:
        # Redis is unavailable. The limit cannot be counted, and refusing every
        # request because a cache blipped is worse than the flood it guards.
        logger.warning("public rate limit unavailable; allowing one request")
        return
    if used > ceiling:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Try again in a little while.",
            headers={"Retry-After": "3600"},
        )
