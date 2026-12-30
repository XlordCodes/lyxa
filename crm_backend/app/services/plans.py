# app/services/plans.py
"""
What each plan allows, and how much of it a workspace is using.

A plan is a row of facts, not a row in a table: the catalogue lives here so a
price or a limit is changed in one place and every reader - the seat check, the
billing screen, the tests - sees the same number. What a workspace *is on* is
data (``tenants.plan``), because that changes without a deploy.

The numbers below are provisional and deliberately in one dict: the pricing
matrix is Syed's decision, not a build decision. Until he sets it, the product
enforces seat limits honestly and says on the billing screen that the price is
not final. Nothing here charges anybody.

There is no per-plan AI ceiling here on purpose. The daily AI limit is one
deployment setting, ``AI_DAILY_REQUEST_QUOTA``, enforced for every workspace by
``app.services.ai_quota``; a plan that advertised 50 or 1,000 while the counter
enforced 200 was a screen promising what a route refused. The per-plan figures
that were sketched here (50 / 200 / 1,000) are recorded in
``docs/BUILD-QUEUE.md`` so the pricing decision can pick them up. When plans are
real, the limiter reads the plan and the billing screen reports what the limiter
reads - one resolver, not two.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    #: Whole rupees per seat per month. None means "not decided yet".
    price_per_seat_inr: Optional[int]
    #: How many people may be in the workspace, the admin included.
    seats_included: int
    blurb: str
    features: List[str] = field(default_factory=list)


#: Ordered cheapest first. ``PLAN_ORDER`` is what the billing screen lists.
PLAN_CATALOGUE: Dict[str, Plan] = {
    "starter": Plan(
        id="starter",
        name="Starter",
        price_per_seat_inr=None,
        seats_included=3,
        blurb="For a small team getting its pipeline into one place.",
        features=["Contacts, companies and deals", "Invoicing and quotes", "Email and WhatsApp from the CRM"],
    ),
    "growth": Plan(
        id="growth",
        name="Growth",
        price_per_seat_inr=None,
        seats_included=10,
        blurb="For a team that runs on the CRM every day.",
        features=["Everything in Starter", "Reports and saved views", "Campaigns and follow-up queues"],
    ),
    "scale": Plan(
        id="scale",
        name="Scale",
        price_per_seat_inr=None,
        seats_included=50,
        blurb="For a sales floor with several teams in one workspace.",
        features=["Everything in Growth", "Audit log and role matrix", "Every report and saved view"],
    ),
}

PLAN_ORDER = ("starter", "growth", "scale")
DEFAULT_PLAN = "starter"


def get(plan_id: Optional[str]) -> Plan:
    """The plan a workspace is on, falling back to the default rather than failing."""
    return PLAN_CATALOGUE.get((plan_id or DEFAULT_PLAN).lower(), PLAN_CATALOGUE[DEFAULT_PLAN])


def catalogue() -> List[Plan]:
    """Every plan, in the order they are shown and bought."""
    return [PLAN_CATALOGUE[plan_id] for plan_id in PLAN_ORDER]


def seat_breakdown(db: Session, tenant_id: int) -> tuple:
    """
    (people, pending): the seats taken by accounts, and the seats promised to
    invitations nobody has accepted yet.

    The screen shows both, because "3 of 3 seats used" and "2 people, 1
    invitation waiting" send an admin to different places to fix it.
    """
    from app.models.auth import User
    from app.models.invite import Invite

    people = (
        db.query(func.count(User.id)).filter(User.tenant_id == tenant_id).scalar() or 0
    )
    pending = (
        db.query(func.count(Invite.id))
        .filter(Invite.tenant_id == tenant_id, Invite.used_at.is_(None))
        .scalar()
        or 0
    )
    return int(people), int(pending)


def seats_used(db: Session, tenant_id: int) -> int:
    """
    People in the workspace, counting the ones who have been invited but have
    not accepted yet.

    A pending invitation is a seat promised: an admin who invites ten people on
    a three-seat plan has already made the promise, and letting the eleventh
    invitation through because nobody has clicked yet is how a workspace ends up
    over its limit with no warning.
    """
    people, pending = seat_breakdown(db, tenant_id)
    return people + pending


class SeatLimitReached(Exception):
    """The workspace has no room left on its plan for another person."""

    def __init__(self, plan: Plan, used: int):
        self.plan = plan
        self.used = used
        super().__init__(
            f"The {plan.name} plan covers {plan.seats_included} people and this workspace "
            f"already has {used}. Move to a bigger plan to add somebody."
        )


def check_seat_available(db: Session, tenant) -> None:
    """Raise ``SeatLimitReached`` when one more person would not fit."""
    plan = get(getattr(tenant, "plan", None))
    used = seats_used(db, tenant.id)
    if used >= plan.seats_included:
        raise SeatLimitReached(plan, used)
