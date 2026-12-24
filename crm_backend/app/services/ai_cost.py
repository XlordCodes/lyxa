# app/services/ai_cost.py
"""
Module: AI Cost
Context: AI Access

What a call cost, and what a workspace has spent this month.

Prices are configuration, in whole paise per thousand tokens, and the result is
rounded to the nearest paise once per call. Nothing here is a float: the monthly
total is the sum of integers, which is the only way a cap can be checked without
arguing about 0.01.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.ai_call import AiCall

logger = logging.getLogger(__name__)

# Workspaces already told that their ceiling cannot bite, so the warning is
# written once per process rather than on every question.
_UNPRICED_WARNED: set = set()


def cost_paise(prompt_tokens: int, completion_tokens: int) -> int:
    """What these tokens cost, rounded to the nearest paise."""
    prompt = int(settings.AI_PRICE_PAISE_PER_1K_INPUT or 0)
    completion = int(settings.AI_PRICE_PAISE_PER_1K_OUTPUT or 0)
    micro = prompt * (prompt_tokens or 0) + completion * (completion_tokens or 0)
    # Micro-paise, because a thousand tokens at a paise each is 1,000 not 1.
    return int(round(micro / 1000))


def usage_from(response) -> Tuple[int, int]:
    """Token counts from a provider response, or zeros when it did not say."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return 0, 0
    return int(getattr(usage, "prompt_tokens", 0) or 0), int(
        getattr(usage, "completion_tokens", 0) or 0
    )


def month_start(now: Optional[datetime] = None) -> datetime:
    """Midnight UTC on the first of the month the moment falls in."""
    now = now or datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def spent_this_month(db: Session, tenant_id: int) -> int:
    """What this workspace has spent on AI calls since the month began, in paise."""
    total = (
        db.query(func.coalesce(func.sum(AiCall.cost_paise), 0))
        .filter(AiCall.tenant_id == tenant_id, AiCall.created_at >= month_start())
        .scalar()
    )
    return int(total or 0)


def budget_paise() -> int:
    """The monthly ceiling in paise, read per call; 0 means no ceiling."""
    return int(settings.AI_MONTHLY_BUDGET_PAISE or 0)


def over_budget(db: Session, tenant_id: int) -> bool:
    """A workspace at or past its ceiling may not make another call."""
    limit = budget_paise()
    if limit <= 0:
        return False
    return spent_this_month(db, tenant_id) >= limit


def priced() -> bool:
    """Whether a token has a price. An unpriced deployment charges nothing."""
    return bool(settings.AI_PRICE_PAISE_PER_1K_INPUT or 0) or bool(
        settings.AI_PRICE_PAISE_PER_1K_OUTPUT or 0
    )


def rupees(paise: int) -> str:
    """Paise as rupees, grouped the way they are written in India."""
    sign = "-" if paise < 0 else ""
    whole, frac = divmod(abs(int(paise)), 100)
    digits = str(whole)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        digits = ",".join(parts + [tail])
    return f"{sign}{digits}.{frac:02d}"


def month_reset(now: Optional[datetime] = None) -> datetime:
    """When the monthly total starts again: midnight UTC on the 1st."""
    start = month_start(now)
    if start.month == 12:
        return start.replace(year=start.year + 1, month=1)
    return start.replace(month=start.month + 1)


class AIBudgetExceeded(Exception):
    """The workspace has spent its monthly AI budget."""

    def __init__(self, tenant_id: int, spent_paise: int, limit_paise: int):
        self.tenant_id = tenant_id
        self.spent_paise = spent_paise
        self.limit_paise = limit_paise
        self.resets_at = month_reset()
        super().__init__(
            f"This workspace has spent Rs {rupees(spent_paise)} of its "
            f"Rs {rupees(limit_paise)} monthly AI budget. "
            f"It starts again on {self.resets_at.date().isoformat()}."
        )


def enforce_budget(db: Session, tenant_id: int) -> int:
    """
    Refuse the next call when the month's spend has reached the ceiling.

    Returns what has been spent, so a caller can report it. A ceiling of zero
    means no ceiling. A ceiling with no prices can never be reached, which is a
    configuration mistake rather than a reason to refuse every question: it is
    logged once and the call goes ahead, the same way a missing Redis counter
    does not take the assistant offline.
    """
    limit = budget_paise()
    spent = spent_this_month(db, tenant_id)
    if limit <= 0:
        return spent
    if not priced() and tenant_id not in _UNPRICED_WARNED:
        _UNPRICED_WARNED.add(tenant_id)
        logger.warning(
            "tenant %s has a monthly AI budget of %s paise but no token prices are set, "
            "so the ceiling can never be reached",
            tenant_id,
            limit,
        )
    if spent >= limit:
        raise AIBudgetExceeded(tenant_id, spent, limit)
    return spent
