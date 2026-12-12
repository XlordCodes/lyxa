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

from datetime import datetime, timezone
from typing import Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.ai_call import AiCall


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
    now = now or datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def spent_this_month(db: Session, tenant_id: int) -> int:
    total = (
        db.query(func.coalesce(func.sum(AiCall.cost_paise), 0))
        .filter(AiCall.tenant_id == tenant_id, AiCall.created_at >= month_start())
        .scalar()
    )
    return int(total or 0)


def budget_paise() -> int:
    return int(settings.AI_MONTHLY_BUDGET_PAISE or 0)


def over_budget(db: Session, tenant_id: int) -> bool:
    """A workspace at or past its ceiling may not make another call."""
    limit = budget_paise()
    if limit <= 0:
        return False
    return spent_this_month(db, tenant_id) >= limit
