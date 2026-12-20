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
    """One view. Returns None when there is no visitor to attach it to."""
    visitor = (visitor_id or "").strip()[:64]
    if not visitor:
        return None
    row = PageView(tenant_id=tenant_id, visitor_id=visitor, path=clean_path(path))
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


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
