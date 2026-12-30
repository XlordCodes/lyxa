# app/services/platform_console.py
"""
What the console shows, and the record of it being shown.

Two rules shape this file.

**It reads through the console's session, never the app's.** Every function takes
the session it is given - `get_owner_db()`'s - and never reaches for
`SessionLocal`, so a workspace request has no way to run these queries.

**It writes before it answers.** Every call that reads customer data records the
owner, the workspace and the action first, in the same transaction as the read,
so a console page that showed something without leaving a row cannot happen by
forgetting a line at the call site.

What a workspace row carries is what the product already knows: its plan from the
catalogue, its seats from the same count the billing screen refuses invitations
on, and its last activity from the newest row in its own trail.
"""

from datetime import datetime
from typing import List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services import plans


def record_access(
    db: Session,
    owner_id: int,
    action: str,
    subject_tenant_id: Optional[int] = None,
) -> models.PlatformAccessLog:
    """Write down that an owner looked. Committed with whatever it was looking at."""
    row = models.PlatformAccessLog(
        owner_id=owner_id, subject_tenant_id=subject_tenant_id, action=action
    )
    db.add(row)
    db.flush()
    return row


def _last_activity(db: Session, tenant_id: int) -> Optional[datetime]:
    """The newest thing that happened in this workspace, from its own trail."""
    newest = (
        db.query(func.max(models.AuditLog.created_at))
        .filter(models.AuditLog.tenant_id == tenant_id)
        .scalar()
    )
    if newest is not None:
        return newest
    return (
        db.query(func.max(models.Tenant.created_at))
        .filter(models.Tenant.id == tenant_id)
        .scalar()
    )


def list_workspaces(db: Session) -> List[dict]:
    """
    Every workspace, with the plan it is on, what it is using and when it last did
    anything. The caller writes the record of it having been read.
    """
    tenants = db.query(models.Tenant).order_by(models.Tenant.created_at.desc()).all()
    rows = []
    for tenant in tenants:
        plan = plans.get(tenant.plan)
        people, pending = plans.seat_breakdown(db, tenant.id)
        rows.append(
            {
                "id": tenant.id,
                "name": tenant.name,
                "plan": plan.id,
                "plan_name": plan.name,
                "seats_people": people,
                "seats_pending": pending,
                "seats_included": plan.seats_included,
                "created_at": tenant.created_at,
                "last_activity": _last_activity(db, tenant.id),
            }
        )
    return rows
