# app/api/activities.py
"""
Module: Activity Capture API
Context: Pod C - AI Access.

The way a conversation gets into the workspace, by hand: ``POST /activities``
stores one activity from fields the caller supplies.

It used to have a sibling, ``POST /activities/paste``, which took a forwarded
email or a calendar export and parsed it. That was a second door to the same
room and the weaker one: it relied on a signed-in member's session where the
ingest routes rely on a workspace key, and no screen ever reached it, so the only
callers were tests. The parsing itself lives where it is used - ``POST
/ingest/email`` and ``POST /ingest/calendar`` in app/api/ingest.py, which parse
the same formats, deduplicate by message id and are tested there.

Both require a signed-in member, so there is no anonymous surface: nothing here
can be written by someone who does not already have a session in the workspace.
The tenant comes from that session and is never a field in the request.

Capture writes an activity row and nothing else. It does not touch the contact,
the lead, the deal or the invoice it mentions; linking an activity to a contact
is a reference, not an edit.
"""

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.activity import CHANNELS, DIRECTIONS
from app.models.auth import User
from app.services.activity_service import ActivityError, ActivityService

router = APIRouter()
logger = logging.getLogger(__name__)


class CaptureRequest(BaseModel):
    channel: str = Field(..., description=f"One of {', '.join(CHANNELS)}.")
    body: str = Field(..., min_length=1, description="The text, as it arrived.")
    subject: Optional[str] = Field(None, max_length=500)
    direction: str = Field("inbound", description=f"One of {', '.join(DIRECTIONS)}.")
    occurred_at: Optional[datetime] = None
    participants: Optional[List[Any]] = None
    thread_key: Optional[str] = Field(None, max_length=255)
    external_id: Optional[str] = Field(None, max_length=255)
    contact_id: Optional[int] = Field(None, ge=1)
    lead_id: Optional[int] = Field(None, ge=1)




class CapturedActivity(BaseModel):
    id: int
    created: bool
    channel: str
    subject: Optional[str] = None
    occurred_at: Optional[datetime] = None
    contact_id: Optional[int] = None
    lead_id: Optional[int] = None


def _tenant(current_user: User) -> int:
    tenant_id = getattr(current_user, "tenant_id", None)
    if not tenant_id:
        raise HTTPException(status_code=403, detail="This user has no workspace.")
    return tenant_id


@router.post("", response_model=CapturedActivity, status_code=201)
def capture_activity(
    payload: CaptureRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Record one thing that happened: an email, a call, a note.

    ``created`` in the answer says whether this was a new row or one the
    workspace had already recorded, which is what makes a retried capture safe.
    """
    service = ActivityService(db)
    try:
        row, created = service.capture(
            tenant_id=_tenant(current_user),
            channel=payload.channel,
            body=payload.body,
            occurred_at=payload.occurred_at,
            direction=payload.direction,
            subject=payload.subject,
            participants=payload.participants,
            thread_key=payload.thread_key,
            external_id=payload.external_id,
            contact_id=payload.contact_id,
            lead_id=payload.lead_id,
        )
    except ActivityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return CapturedActivity(
        id=row.id,
        created=created,
        channel=row.channel,
        subject=row.subject,
        occurred_at=row.occurred_at,
        contact_id=row.contact_id,
        lead_id=row.lead_id,
    )


@router.get("", response_model=List[CapturedActivity])
def list_activities(
    contact_id: Optional[int] = Query(None, ge=1),
    lead_id: Optional[int] = Query(None, ge=1),
    limit: int = Query(25, ge=1, le=25),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """One customer's or one lead's activity. Neither named answers nothing."""
    service = ActivityService(db)
    tenant_id = _tenant(current_user)
    if contact_id:
        rows = service.for_contact(tenant_id, contact_id, limit=limit)
    elif lead_id:
        rows = service.for_lead(tenant_id, lead_id, limit=limit)
    else:
        rows = []
    return [
        CapturedActivity(
            id=row.id,
            created=True,
            channel=row.channel,
            subject=row.subject,
            occurred_at=row.occurred_at,
            contact_id=row.contact_id,
            lead_id=row.lead_id,
        )
        for row in rows
    ]
