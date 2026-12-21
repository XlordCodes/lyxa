# app/services/page_views.py
"""
Module: Page views
Context: Evidence instead of scores

Three jobs, and nothing else:

* record a view, from a page that carries the snippet;
* stitch the views one browser already made onto the person who just identified
  themselves through a form;
* answer "who opened this page, how many times, since when" - the question a
  shop actually asks - with names, counts and dates, and no score.

The rules that make this honest rather than creepy:

* **A visitor id is the page's own random string.** It is not a fingerprint and
  is not matched against anything else. Two devices are two visitors, and the
  product never pretends otherwise.
* **An unnamed visit is not a lead.** It is stored, because the stitch needs it,
  and it is dropped from every answer until somebody identifies themselves.
* **Nothing is inferred.** No score, no ranking by "intent", no guess about who
  is serious. The count and the pages are the evidence; the reading of it is the
  shop's.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.crm import Lead
from app.models.page_view import PageView

logger = logging.getLogger(__name__)

#: The longest path this will store. A real path is short; anything longer is a
#: probe, and truncating is kinder than refusing to record a real visit.
PATH_CAP = 512

#: How many days back an answer may look, and how many views a query may ask
#: for at most. Both are ceilings on what one request can make the database do.
MAX_DAYS = 365
MAX_MIN_VIEWS = 100

#: How long a person has to have been away before coming back counts as a
#: revisit. A second page in the same session is reading; a second visit the
#: next day is somebody coming back, and that is the thing worth a bell.
REVISIT_GAP = timedelta(hours=12)


def clean_path(raw: str) -> str:
    """
    The path as evidence, not as a tracking device.

    The query string is dropped on purpose: what a person looked at is the
    evidence, and the query string is where campaign tags and anything else a
    page happened to put there lives. A path that is not a path is stored as
    "/" rather than refused - a page misconfigured for a week should not read as
    a broken product.
    """
    value = (raw or "").strip()
    if not value:
        return "/"
    value = value.split("#", 1)[0].split("?", 1)[0]
    if not value.startswith("/"):
        value = "/" + value
    return value[:PATH_CAP]


def record(db: Session, tenant_id: int, visitor_id: str, path: str) -> Optional[PageView]:
    """One view, and a bell if this is somebody coming back. None when there is no visitor."""
    visitor = (visitor_id or "").strip()[:64]
    if not visitor:
        return None

    # Who this browser has been, and whether they were here a while ago. Read
    # before the insert so "the last time" is not this view.
    previous = (
        db.query(PageView)
        .filter(PageView.tenant_id == tenant_id, PageView.visitor_id == visitor)
        .order_by(PageView.occurred_at.desc())
        .first()
    )

    row = PageView(
        tenant_id=tenant_id,
        visitor_id=visitor,
        path=clean_path(path),
        # A browser already known to be somebody stays that person: once the
        # stitch has happened, later visits are theirs without asking again.
        lead_id=previous.lead_id if previous is not None else None,
        contact_id=previous.contact_id if previous is not None else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    if previous is not None and previous.lead_id is not None:
        _maybe_alert_revisit(db, tenant_id, previous, row)
    return row


def _maybe_alert_revisit(db: Session, tenant_id: int, previous: PageView, current: PageView) -> bool:
    """
    Tell somebody that a customer they had already heard from came back.

    Only when the gap is real (REVISIT_GAP), only about a person who is already
    in the ledger, and at most once a day per person: a shop that gets a bell
    for every page view stops reading the bells. The alert says what was looked
    at and when they were last here, and it never says what it means.
    """
    now = current.occurred_at or datetime.now(timezone.utc)
    last = previous.occurred_at
    if last is None or (now - last) < REVISIT_GAP:
        return False

    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if tenant is not None and not tenant.page_revisit_alerts:
        # The workspace turned the bell off. The views are still recorded: the
        # switch silences the bell, it does not stop the evidence.
        return False

    lead = db.query(Lead).filter(Lead.tenant_id == tenant_id, Lead.id == previous.lead_id).first()
    if lead is None:
        return False

    from app.services.notifications import notify

    when = last.strftime("%d %b")
    return notify(
        tenant_id=tenant_id,
        user_ids=[lead.owner_id] if lead.owner_id else _workspace_admins(db, tenant_id),
        kind="page_revisit",
        title=f"{lead.name} came back to your site",
        body=(
            f"They were last here on {when}, and just opened {current.path}. "
            "That is what happened, not what it means."
        ),
        link=f"/evidence?lead={lead.id}",
        dedupe_key=f"page-revisit:{lead.id}:{now.strftime('%Y-%m-%d')}",
        # The caller's session, so the bell lands in the same transaction as the
        # view that caused it: a view that is rolled back rings nothing.
        session=db,
    )


def _workspace_admins(db: Session, tenant_id: int) -> List[int]:
    """Who to tell when the lead has no owner: the people who run the workspace."""
    from app.models.auth import Role, User

    rows = (
        db.query(User.id)
        .join(Role, User.role_id == Role.id)
        .filter(User.tenant_id == tenant_id, Role.name == "admin")
        .limit(10)
        .all()
    )
    return [row[0] for row in rows]


def stitch(db: Session, tenant_id: int, visitor_id: str, lead: Lead) -> int:
    """
    Attach this visitor's unattributed views to the person they just became.

    Only rows with no lead are touched: a view that already belongs to somebody
    stays with them, so a shared browser cannot move one person's history onto
    another. Returns how many rows were attached, which the caller does not need
    but a test does.
    """
    visitor = (visitor_id or "").strip()[:64]
    if not visitor:
        return 0
    attached = (
        db.query(PageView)
        .filter(
            PageView.tenant_id == tenant_id,
            PageView.visitor_id == visitor,
            PageView.lead_id.is_(None),
        )
        .update({PageView.lead_id: lead.id, PageView.contact_id: getattr(lead, "contact_id", None)})
    )
    db.commit()
    return int(attached or 0)


def who_opened(
    db: Session,
    tenant_id: int,
    *,
    path: Optional[str] = None,
    min_views: int = 1,
    days: int = 7,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """
    The people who opened a page, most views first, with the dates.

    Named people only: a visit nobody has identified is not a person and does
    not appear. The answer is a count and the last time, in words the screen and
    the assistant both use.
    """
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=max(1, min(int(days or 7), MAX_DAYS)))
    floor = max(1, min(int(min_views or 1), MAX_MIN_VIEWS))

    query = (
        db.query(
            PageView.lead_id,
            Lead.name.label("lead_name"),
            func.count(PageView.id).label("views"),
            func.min(PageView.occurred_at).label("first_seen"),
            func.max(PageView.occurred_at).label("last_seen"),
            func.min(PageView.path).label("a_path"),
        )
        .join(Lead, Lead.id == PageView.lead_id)
        .filter(
            PageView.tenant_id == tenant_id,
            PageView.lead_id.isnot(None),
            PageView.occurred_at >= since,
        )
    )
    if path:
        query = query.filter(PageView.path == clean_path(path))
    rows = (
        query.group_by(PageView.lead_id, Lead.name)
        .having(func.count(PageView.id) >= floor)
        .order_by(func.count(PageView.id).desc(), func.max(PageView.occurred_at).desc())
        .limit(100)
        .all()
    )

    return [
        {
            "lead_id": row.lead_id,
            "name": row.lead_name,
            "views": int(row.views),
            "first_seen": row.first_seen,
            "last_seen": row.last_seen,
            "path": clean_path(path) if path else row.a_path,
        }
        for row in rows
    ]


def pages_for_lead(db: Session, tenant_id: int, lead_id: int, days: int = 30) -> List[Dict[str, Any]]:
    """What one person looked at, in order. The evidence behind their name."""
    since = datetime.now(timezone.utc) - timedelta(days=max(1, min(int(days or 30), MAX_DAYS)))
    rows = (
        db.query(PageView)
        .filter(
            PageView.tenant_id == tenant_id,
            PageView.lead_id == lead_id,
            PageView.occurred_at >= since,
        )
        .order_by(PageView.occurred_at.asc())
        .limit(200)
        .all()
    )
    return [{"path": row.path, "at": row.occurred_at} for row in rows]
