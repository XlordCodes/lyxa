# app/api/billing.py
"""
The plan this workspace is on, and what is left of it.

Read-only about money on purpose: nothing here charges anybody or calls a
payment provider. What it does is make the workspace's plan a fact the product
can act on - the seat check on invitations reads the same catalogue - and give
the billing screen one honest answer: this plan, this many people of this many
allowed, here is what the next one includes.

The AI allowance is reported from ``app.services.ai_quota.daily_limit()``, the
function the limiter itself calls, so the screen cannot show a number the routes
do not enforce. It is one limit for the whole deployment today; when plans carry
their own ceilings the limiter reads the plan and this number follows it.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import database, models
from app.core.permissions import require_admin, require_viewer
from app.services import ai_quota, plans

router = APIRouter(tags=["Billing"])


class PlanOut(BaseModel):
    id: str
    name: str
    price_per_seat_inr: Optional[int] = None
    seats_included: int
    blurb: str
    features: List[str] = []
    current: bool = False


class BillingOut(BaseModel):
    plan: PlanOut
    seats_used: int
    #: Seats held by people who have accounts.
    seats_people: int
    #: Seats promised to invitations nobody has accepted yet.
    seats_pending: int
    seats_included: int
    seats_left: int
    #: The AI answers this workspace may ask for in a day, as the routes count
    #: them. 0 means the deployment sets no limit.
    ai_calls_per_day: int
    plans: List[PlanOut]
    #: False until the prices are set. The screen says so rather than showing a
    #: number nobody agreed to.
    prices_set: bool


class ChangePlanIn(BaseModel):
    plan: str


def _plan_out(plan: plans.Plan, current_id: str) -> PlanOut:
    return PlanOut(
        id=plan.id,
        name=plan.name,
        price_per_seat_inr=plan.price_per_seat_inr,
        seats_included=plan.seats_included,
        blurb=plan.blurb,
        features=list(plan.features),
        current=plan.id == current_id,
    )


def _billing(db: Session, tenant: models.Tenant) -> BillingOut:
    plan = plans.get(tenant.plan)
    people, pending = plans.seat_breakdown(db, tenant.id)
    used = people + pending
    return BillingOut(
        plan=_plan_out(plan, plan.id),
        seats_used=used,
        seats_people=people,
        seats_pending=pending,
        seats_included=plan.seats_included,
        seats_left=max(plan.seats_included - used, 0),
        ai_calls_per_day=ai_quota.daily_limit(),
        plans=[_plan_out(entry, plan.id) for entry in plans.catalogue()],
        prices_set=all(entry.price_per_seat_inr is not None for entry in plans.catalogue()),
    )


@router.get("", response_model=BillingOut)
def read_billing(
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(require_viewer()),
):
    """Anybody in the workspace may see which plan it is on and how many seats are left."""
    tenant = db.query(models.Tenant).filter(models.Tenant.id == current_user.tenant_id).first()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No workspace.")
    return _billing(db, tenant)


@router.post("/plan", response_model=BillingOut)
def change_plan(
    payload: ChangePlanIn,
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(require_admin()),
):
    """
    Move the workspace to another plan.

    A downgrade is refused when the workspace already has more people than the
    smaller plan covers: silently leaving a workspace over its limit would mean
    the next invitation fails with no explanation of why.
    """
    plan_id = (payload.plan or "").lower()
    if plan_id not in plans.PLAN_CATALOGUE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="That is not a plan this workspace can move to.",
        )

    tenant = db.query(models.Tenant).filter(models.Tenant.id == current_user.tenant_id).first()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No workspace.")

    target = plans.PLAN_CATALOGUE[plan_id]

    # A workspace admin may move the workspace down, never up.
    #
    # The red team, signed in as an ordinary workspace admin, posted
    # {"plan": "scale"} and got the top plan: fifty seats and a thousand AI
    # calls a day, for nothing. The catalogue is public and the route was the
    # only thing between an admin and any plan in it.
    #
    # Moving up is a purchase, and this product has no way to take one yet. Until
    # it does, the honest answer is that the move needs a payment this workspace
    # cannot make here - not a silent grant, and not a button that pretends.
    current = plans.get(tenant.plan)
    if plans.PLAN_ORDER.index(target.id) > plans.PLAN_ORDER.index(current.id):
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                f"Moving from {current.name} to {target.name} needs a payment, and this "
                "workspace cannot take one here yet. Nothing has changed."
            ),
        )

    used = plans.seats_used(db, tenant.id)
    if used > target.seats_included:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{target.name} covers {target.seats_included} people and this workspace has "
                f"{used}. Remove somebody first, or pick a bigger plan."
            ),
        )

    tenant.plan = target.id
    db.commit()
    db.refresh(tenant)
    return _billing(db, tenant)
