# app/schemas/sales_targets.py
"""What a target looks like going in, and what comes back with its progress."""

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class TargetIn(BaseModel):
    """A period, an amount, and optionally one person it belongs to."""

    period_start: date
    period_end: date
    #: In cents, like every other amount in the pipeline, so a comparison with a
    #: deal's value is the same arithmetic on both sides.
    amount_cents: int = Field(gt=0)
    owner_id: Optional[int] = None
    #: Left out, the target is in the workspace's currency, like a new deal.
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)


class TargetOut(BaseModel):
    id: int
    owner_id: Optional[int] = None
    period_start: date
    period_end: date
    amount_cents: int
    currency: str
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class TargetProgressOut(BaseModel):
    """A target and what has actually been won against it."""

    id: int
    owner_id: Optional[int] = None
    period_start: date
    period_end: date
    currency: str
    amount_cents: int
    achieved_cents: int
    remaining_cents: int
    #: Whole percent, floored: 99.9% is not 100%, and over target keeps going.
    percent: int
    #: Won deals with no closing date, which count in no period. Said out loud
    #: rather than hidden, because it is the difference between a number that is
    #: complete and one that is not.
    won_deals_without_a_date: int = 0
