# app/services/round_robin.py
"""
Who gets the next lead.

Round robin, over the people in one workspace, in id order: the first person with
an id higher than the one picked last time, wrapping to the first. Two properties
make it worth writing down rather than inlining at the one call site.

**It is serialised.** Two leads arriving at the same moment would otherwise read
the same "last picked" and give both to the same person, which is the one failure
a round robin exists to prevent. The workspace row is locked for the length of
the choice, so the second caller waits and then sees the first caller's answer.

**It never reaches across workspaces.** The people are read with the workspace
named in the query, not from a session that happens to be scoped, because this
runs inside a lead's own transaction and a mistake here hands one customer's
enquiry to another customer's staff.

**It deals only to people who can act, and only to those here this week.** The
rotation reads the same list the conversation assignment reads - admins and
members, never a viewer - and then keeps the people the workspace put in the pool
and who are Available right now. Two separate questions: the pool is an admin's
decision made once, and Away is a temporary state the person sets themselves.

**When nobody can take it.** A lead goes to the workspace's fallback owner, and
if that person is Away too the lead is left unassigned on purpose. A lead parked
on somebody who cannot act on it is worse than one that says nobody has it, and
the leads list has a filter for exactly that.

The setting is per workspace and defaults to on: a workspace that wants leads to
stay with whoever entered them turns it off, and then this returns nothing and the
caller keeps its own owner.
"""

from typing import Optional

from sqlalchemy.orm import Session

from app import models
from app.core.roles import ROLE_ADMIN
from app.services.assignment import assignable_members

#: The two words a person's assignment status can be. Away is temporary and the
#: person sets it themselves; it is not the same question as pool membership.
AVAILABLE = "available"
AWAY = "away"


def next_owner(db: Session, tenant_id: int) -> Optional[int]:
    """
    The person the next lead belongs to, or None when this workspace has the
    rotation switched off (or has nobody in it).
    """
    tenant = (
        db.query(models.Tenant)
        .filter(models.Tenant.id == tenant_id)
        .with_for_update()
        .first()
    )
    if tenant is None or not tenant.round_robin_leads:
        return None

    people = [
        person.id
        for person in assignable_members(db, tenant_id)
        if person.in_lead_pool and person.assignment_status == AVAILABLE
    ]

    if not people:
        # Nobody in the pool can take it. The workspace names one person to fall
        # back to; if they are away as well, the lead is left for a person to
        # hand out rather than parked on somebody who cannot act on it.
        return _fallback_owner(db, tenant_id, tenant)

    last = tenant.round_robin_last_user_id
    chosen = people[0] if last is None else next(
        (person for person in people if person > last), people[0]
    )
    tenant.round_robin_last_user_id = chosen
    db.flush()
    return chosen


def _fallback_owner(db: Session, tenant_id: int, tenant) -> Optional[int]:
    """
    The workspace's fallback owner, or None when they cannot take it either.

    The fallback is a person the workspace named, not a member of the rotation,
    so it is read by id and only its availability is checked: being left out of
    the pool means "do not deal them leads in turn", not "never give them one".
    """
    fallback_id = tenant.lead_assignment_fallback_user_id
    if fallback_id:
        person = (
            db.query(models.User)
            .filter(models.User.id == fallback_id, models.User.tenant_id == tenant_id)
            .first()
        )
    else:
        # No fallback has been chosen yet. The product default is the workspace's
        # owner, and this product has no owner column: the admin who created the
        # workspace is its first admin, so that is who is meant, and it is chosen
        # by id so the same workspace always answers the same way.
        person = (
            db.query(models.User)
            .join(models.Role, models.User.role_id == models.Role.id)
            .filter(
                models.User.tenant_id == tenant_id,
                models.Role.name == ROLE_ADMIN,
            )
            .order_by(models.User.id)
            .first()
        )
    if person is None or person.assignment_status != AVAILABLE:
        return None
    return person.id
