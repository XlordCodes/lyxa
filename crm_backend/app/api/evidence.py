# app/api/evidence.py
"""
Module: Evidence API
Context: What a customer looked at, instead of a score

Two public-shaped things and two that a member reads:

* the beacon a page posts to - public, because the visitor has no account, and
  answered the same way whatever happens, exactly like the form door;
* the answer a person reads: who opened this page, how many times, since when.

There is deliberately no score, no ranking by intent and no "hot lead" badge.
The product shows the pages in order and the count; deciding what it means is
the shop's job, and that is the position this feature exists to hold.
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.client_ip import client_ip as client_ip_of
from app.core.permissions import require_viewer
from app.database import get_db
from app.models.auth import User
from app.services import lead_capture, page_views, public_rate_limit

router = APIRouter()

#: How many views one network may post in an hour, and one form's page may post.
#: A busy page is a real thing, so these are far above the form's ceilings; they
#: exist so a beacon cannot be used to fill a workspace's table.
VIEW_NETWORK_HOURLY = 6000
VIEW_FORM_HOURLY = 3000


class ViewIn(BaseModel):
    """What the snippet posts."""

    #: The page's own random id for this browser. Not a fingerprint.
    visitor_id: str = Field(..., max_length=64)
    path: str = Field("", max_length=512)


class ViewAccepted(BaseModel):
    """The same answer whatever happened to the view."""

    ok: bool


class VisitorOut(BaseModel):
    """One person who opened a page."""

    lead_id: int
    name: str
    views: int
    first_seen: datetime
    last_seen: datetime
    path: str


class PageOut(BaseModel):
    """One page, and when it was opened."""

    path: str
    at: datetime


@router.post("/capture/view/{token}", response_model=ViewAccepted)
async def record_view(
    token: str,
    payload: ViewIn,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    One page view from a shop's own site.

    Public, because the person reading the page has no account. Everything about
    the answer is the form door's: a token that matches nothing, a form that is
    off, a view over a ceiling and a view that was stored all answer the same
    thing, so this cannot be used to find out which tokens are real.
    """
    form = lead_capture.form_for_token(db, token)
    if form is None or not form.enabled:
        return {"ok": True}

    try:
        await public_rate_limit.check("view-ip", client_ip_of(request), limit=VIEW_NETWORK_HOURLY)
        await public_rate_limit.check("view-form", str(form.id), limit=VIEW_FORM_HOURLY)
    except HTTPException:
        return {"ok": True}

    from app.core.context import set_tenant_id
    from app.database import apply_tenant_context

    set_tenant_id(form.tenant_id)
    apply_tenant_context(db)
    page_views.record(db, form.tenant_id, payload.visitor_id, payload.path)
    return {"ok": True}


@router.get("/evidence/who-opened", response_model=List[VisitorOut])
def who_opened(
    path: Optional[str] = Query(None, max_length=512),
    min_views: int = Query(1, ge=1, le=page_views.MAX_MIN_VIEWS),
    days: int = Query(7, ge=1, le=page_views.MAX_DAYS),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    "Show me everyone who opened the price page three times this week."

    Named people only, most views first. A visit nobody has identified is not a
    person and does not appear here.
    """
    return page_views.who_opened(
        db, current_user.tenant_id, path=path, min_views=min_views, days=days
    )


@router.get("/evidence/leads/{lead_id}/pages", response_model=List[PageOut])
def lead_pages(
    lead_id: int,
    days: int = Query(30, ge=1, le=page_views.MAX_DAYS),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """What one person looked at, in order. Their own evidence, not a verdict."""
    from app.models.crm import Lead

    lead = (
        db.query(Lead)
        .filter(Lead.tenant_id == current_user.tenant_id, Lead.id == lead_id)
        .first()
    )
    if lead is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such lead in this workspace.")
    return page_views.pages_for_lead(db, current_user.tenant_id, lead_id, days=days)
