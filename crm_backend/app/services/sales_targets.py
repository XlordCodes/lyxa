# app/services/sales_targets.py
"""
Sales targets, and what has actually been won against them.

The product had a weighted forecast and nothing to compare it to. A target is a
period, an amount, a currency, and optionally one person; the actual is the value
of the deals won inside that period.

Two rules are load-bearing here:

- A deal counts in the period it CLOSED in, not the period it was created in, and
  not the period it was expected to close in. A target is about what was sold.
- A won deal with no closing date counts in no period. It is not guessed into the
  quarter it happens to have been created in, and it is not silently dropped
  either: the response says how many such deals exist, so the number on the screen
  can be read for what it is.
"""

from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.errors import Refusal
from app.models.crm import Deal, DealStage, SalesTarget
from app.services import deal_stages
from app.services.money import new_document_currency


def _bounds(period_start: date, period_end: date):
    """The half-open instant range a target covers, in UTC."""
    return (
        datetime.combine(period_start, time.min, tzinfo=timezone.utc),
        datetime.combine(period_end, time.max, tzinfo=timezone.utc),
    )


def set_target(
    db: Session,
    tenant_id: int,
    *,
    period_start: date,
    period_end: date,
    amount_cents: int,
    owner_id: Optional[int] = None,
    currency: Optional[str] = None,
    actor_id: Optional[int] = None,
) -> SalesTarget:
    """
    Set or replace the target for a period.

    Setting it twice replaces it rather than stacking a second one: two targets
    for one period is a question with two answers, and whichever the screen picked
    would be a coin toss.
    """
    if period_end < period_start:
        raise Refusal("A period ends on or after the day it starts.")
    if amount_cents <= 0:
        raise Refusal("A target of nothing is not a target. Give it an amount above zero.")

    code = (currency or "").strip().upper() or new_document_currency(db, tenant_id)

    existing = (
        db.query(SalesTarget)
        .filter(
            SalesTarget.tenant_id == tenant_id,
            SalesTarget.period_start == period_start,
            SalesTarget.currency == code,
            SalesTarget.owner_id.is_(None) if owner_id is None else SalesTarget.owner_id == owner_id,
        )
        .first()
    )
    if existing is not None:
        existing.period_end = period_end
        existing.amount_cents = amount_cents
        existing.created_by = actor_id
        db.commit()
        db.refresh(existing)
        return existing

    target = SalesTarget(
        tenant_id=tenant_id,
        owner_id=owner_id,
        period_start=period_start,
        period_end=period_end,
        amount_cents=amount_cents,
        currency=code,
        created_by=actor_id,
    )
    db.add(target)
    db.commit()
    db.refresh(target)
    return target


def list_targets(db: Session, tenant_id: int, *, owner_id: Optional[int] = None) -> List[SalesTarget]:
    """This workspace's targets, newest period first, optionally for one person."""
    query = db.query(SalesTarget).filter(SalesTarget.tenant_id == tenant_id)
    if owner_id is not None:
        query = query.filter(SalesTarget.owner_id == owner_id)
    return query.order_by(SalesTarget.period_start.desc()).all()


def delete_target(db: Session, tenant_id: int, target_id: int) -> None:
    """Remove a target. Another workspace's id is refused like one that never existed."""
    target = (
        db.query(SalesTarget)
        .filter(SalesTarget.id == target_id, SalesTarget.tenant_id == tenant_id)
        .first()
    )
    if target is None:
        raise Refusal("No such target in this workspace.")
    db.delete(target)
    db.commit()


def won_by_currency(
    db: Session, tenant_id: int, period_start: date, period_end: date, owner_id: Optional[int] = None
) -> Dict[str, int]:
    """
    What was won inside the period, in cents, per currency.

    Grouped by the deal's own currency: rupees and dollars do not add up, and a
    target in one of them is measured against the deals in that one.
    """
    start, end = _bounds(period_start, period_end)
    won_stages = [stage.id for stage in deal_stages.stages_for(db, tenant_id) if stage.is_won]
    if not won_stages:
        return {}

    query = (
        db.query(Deal.currency, func.coalesce(func.sum(Deal.value_cents), 0))
        .filter(
            Deal.tenant_id == tenant_id,
            Deal.stage_id.in_(won_stages),
            Deal.closed_at.isnot(None),
            Deal.closed_at >= start,
            Deal.closed_at <= end,
        )
        .group_by(Deal.currency)
    )
    if owner_id is not None:
        query = query.filter(Deal.seller_id == owner_id)
    return {(currency or "").upper(): int(total or 0) for currency, total in query.all()}


def undated_won_count(db: Session, tenant_id: int) -> int:
    """
    Won deals with no closing date, which therefore count in no period.

    Reported rather than hidden: a target met "except for the deals nobody dated"
    is a different sentence from one met outright.
    """
    won_stages = [stage.id for stage in deal_stages.stages_for(db, tenant_id) if stage.is_won]
    if not won_stages:
        return 0
    return (
        db.query(func.count(Deal.id))
        .filter(
            Deal.tenant_id == tenant_id,
            Deal.stage_id.in_(won_stages),
            Deal.closed_at.is_(None),
        )
        .scalar()
        or 0
    )


def progress(
    db: Session, tenant_id: int, *, owner_id: Optional[int] = None
) -> List[dict]:
    """
    Every target with what has been won against it, and how far along it is.

    The percentage is computed here rather than on a screen, so two screens cannot
    disagree about the same target - the same reason invoice balances are computed
    on the server.
    """
    rows: List[dict] = []
    for target in list_targets(db, tenant_id, owner_id=owner_id):
        won = won_by_currency(db, tenant_id, target.period_start, target.period_end, target.owner_id)
        achieved = won.get((target.currency or "").upper(), 0)
        amount = int(target.amount_cents or 0)
        rows.append(
            {
                "id": target.id,
                "owner_id": target.owner_id,
                "period_start": target.period_start,
                "period_end": target.period_end,
                "currency": target.currency,
                "amount_cents": amount,
                "achieved_cents": achieved,
                "remaining_cents": max(amount - achieved, 0),
                # Whole percent, floored, so 99.9% is not shown as 100%. Over
                # target keeps going: 140% is a number people want to see.
                "percent": int(Decimal(achieved) * 100 / Decimal(amount)) if amount else 0,
                "won_deals_without_a_date": undated_won_count(db, tenant_id),
            }
        )
    return rows
