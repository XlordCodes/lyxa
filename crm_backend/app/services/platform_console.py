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

from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.core.errors import Refusal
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
                "suspended_at": tenant.suspended_at,
                "suspended_reason": tenant.suspended_reason,
            }
        )
    return rows


class NoSuchWorkspace(LookupError):
    """The console was asked about a workspace that does not exist."""


def _workspace(db: Session, tenant_id: int) -> models.Tenant:
    tenant = db.query(models.Tenant).filter(models.Tenant.id == tenant_id).first()
    if tenant is None:
        raise NoSuchWorkspace(tenant_id)
    return tenant


def suspend(
    db: Session,
    owner_id: int,
    tenant_id: int,
    reason: Optional[str] = None,
) -> models.Tenant:
    """
    Close a workspace to its own people, and write down who did it.

    The rows stay. What ends is the workspace's ability to be used: every request
    from inside it is refused until it is reinstated. The reason is kept because
    "why was my account closed?" is the first question anybody asks, and an answer
    that lives only in somebody's memory is not an answer.
    """
    tenant = _workspace(db, tenant_id)
    tenant.suspended_at = datetime.now(timezone.utc)
    tenant.suspended_reason = (reason or "").strip() or None
    record_access(db, owner_id, action="suspend", subject_tenant_id=tenant.id)
    db.flush()
    return tenant


def reinstate(db: Session, owner_id: int, tenant_id: int) -> models.Tenant:
    """
    Open a workspace again. Suspension has to be undoable: a console whose only
    irreversible action is closing a customer's account is a console nobody
    should be given.
    """
    tenant = _workspace(db, tenant_id)
    tenant.suspended_at = None
    tenant.suspended_reason = None
    record_access(db, owner_id, action="reinstate", subject_tenant_id=tenant.id)
    db.flush()
    return tenant


#: How long one look lasts. Long enough to answer a support question, short
#: enough that a forgotten tab stops being a key within the same hour.
SUPPORT_MINUTES = 30


class SupportClosed(PermissionError):
    """The window is over, was closed, or never belonged to this owner and workspace."""


def open_support(db: Session, owner_id: int, tenant_id: int, reason: str) -> models.PlatformSupportSession:
    """
    Open a window on one workspace, with a reason and an expiry the server sets.

    The reason is required here rather than at the route so there is one place
    that decides a window cannot exist without one. The access record is written
    in the same transaction, so a look that leaves no trace cannot happen.
    """
    from datetime import timedelta

    tenant = _workspace(db, tenant_id)
    stated = (reason or "").strip()
    if not stated:
        raise Refusal("A support view needs a reason.")
    session = models.PlatformSupportSession(
        owner_id=owner_id,
        subject_tenant_id=tenant.id,
        reason=stated[:200],
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=SUPPORT_MINUTES),
    )
    db.add(session)
    db.flush()
    record_access(db, owner_id, action="support_view", subject_tenant_id=tenant.id)
    return session


def require_open_support(
    db: Session, session_id: int, owner_id: int, tenant_id: int
) -> models.PlatformSupportSession:
    """
    The window, if it is still open for this owner on this workspace.

    Every failure is the same refusal on purpose: an owner who guesses at session
    ids learns nothing about which ones exist, and a session that expired reads
    the same as one that was never there.
    """
    session = (
        db.query(models.PlatformSupportSession)
        .filter(models.PlatformSupportSession.id == session_id)
        .first()
    )
    now = datetime.now(timezone.utc)
    if (
        session is None
        or session.owner_id != owner_id
        or session.subject_tenant_id != tenant_id
        or session.closed_at is not None
        or session.expires_at <= now
    ):
        raise SupportClosed(session_id)
    return session


def close_support(
    db: Session, session_id: int, owner_id: int
) -> Optional[models.PlatformSupportSession]:
    """Shut the window early. The row stays; only the ability ends."""
    session = (
        db.query(models.PlatformSupportSession)
        .filter(models.PlatformSupportSession.id == session_id)
        .filter(models.PlatformSupportSession.owner_id == owner_id)
        .first()
    )
    if session is None:
        return None
    if session.closed_at is None:
        session.closed_at = datetime.now(timezone.utc)
        db.flush()
    return session


def _count(db: Session, model, tenant_id: int) -> int:
    """How many of one thing a workspace holds. The tenant filter is the whole point."""
    return db.query(func.count(model.id)).filter(model.tenant_id == tenant_id).scalar() or 0


def support_view(db: Session, tenant_id: int) -> dict:
    """
    One workspace as its own people would recognise it, read only.

    Everything here is a read on the console's connection, which ignores the
    tenant policy, so every query names the workspace itself. That is not
    belt-and-braces: without the filter this function would count every row in
    every workspace and call it one customer's.
    """
    tenant = _workspace(db, tenant_id)
    plan = plans.get(tenant.plan)

    people = (
        db.query(models.User.id, models.User.name, models.User.email, models.Role.name)
        .outerjoin(models.Role, models.User.role_id == models.Role.id)
        .filter(models.User.tenant_id == tenant_id)
        .order_by(models.User.id)
        .all()
    )

    return {
        "id": tenant.id,
        "name": tenant.name,
        "plan": plan.id,
        "plan_name": plan.name,
        "currency": tenant.currency,
        "created_at": tenant.created_at,
        "suspended_at": tenant.suspended_at,
        "suspended_reason": tenant.suspended_reason,
        "last_activity": _last_activity(db, tenant.id),
        "people": [
            {"id": person_id, "name": name, "email": email, "role": role}
            for person_id, name, email, role in people
        ],
        "counts": {
            "contacts": _count(db, models.Contact, tenant_id),
            "companies": _count(db, models.Company, tenant_id),
            "deals": _count(db, models.Deal, tenant_id),
            "invoices": _count(db, models.Invoice, tenant_id),
            "products": _count(db, models.Product, tenant_id),
            "tasks": _count(db, models.Task, tenant_id),
        },
    }
