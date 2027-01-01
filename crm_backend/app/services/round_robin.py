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

**It deals only to people who can act.** The rotation reads the same list the
conversation assignment reads: admins and members, minus anyone the workspace has
switched off. Dealing to a viewer would hand a lead to somebody who cannot write
to it, and the rotation would look like it worked.

The setting is per workspace and defaults to on: a workspace that wants leads to
stay with whoever entered them turns it off, and then this returns nothing and the
caller keeps its own owner.
"""

from typing import Optional

from sqlalchemy.orm import Session

from app import models
from app.services.assignment import assignable_members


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

    people = [person.id for person in assignable_members(db, tenant_id)]
    if not people:
        return None

    last = tenant.round_robin_last_user_id
    chosen = people[0] if last is None else next(
        (person for person in people if person > last), people[0]
    )
    tenant.round_robin_last_user_id = chosen
    db.flush()
    return chosen
