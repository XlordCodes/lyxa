# app/api/activities.py
"""
Module: Activity Capture API
Context: Pod C - AI Access.

The way a conversation gets into the workspace. Two endpoints:

- ``POST /activities`` stores one activity from fields the caller supplies.
  This is what a script or a future forwarder posts to.
- ``POST /activities/paste`` takes the text a person actually has - a forwarded
  email, a calendar export, a call transcript, a note - and parses it.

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
from app.services.activity_parsers import parse_email, parse_ics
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


class PasteRequest(BaseModel):
    kind: str = Field(..., description="email, ics, transcript or note.")
    text: str = Field(..., min_length=1)
    contact_id: Optional[int] = Field(None, ge=1)
    lead_id: Optional[int] = Field(None, ge=1)
    subject: Optional[str] = Field(None, max_length=500)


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


@router.post("/paste", response_model=List[CapturedActivity])
def paste_activity(
    payload: PasteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Read what was pasted, store one activity per thing it contains."""
    tenant_id = _tenant(current_user)
    kind = (payload.kind or "").strip().lower()
    text = payload.text.strip()

    try:
        if kind == "email":
            parsed = [parse_email(text)]
        elif kind == "ics":
            parsed = parse_ics(text)
        elif kind in ("transcript", "note"):
            parsed = [
                {
                    "channel": kind,
                    "direction": "internal",
                    "occurred_at": None,
                    "subject": payload.subject,
                    "body": text,
                    "participants": None,
                    "thread_key": None,
                    "external_id": None,
                }
            ]
        else:
            raise HTTPException(
                status_code=422,
                detail="kind must be email, ics, transcript or note.",
            )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    service = ActivityService(db)
    stored: List[CapturedActivity] = []
    try:
        for item in parsed:
            row, created = service.capture(
                tenant_id=tenant_id,
                channel=item["channel"],
                body=item["body"],
                occurred_at=item.get("occurred_at"),
                direction=item.get("direction", "inbound"),
                subject=item.get("subject"),
                participants=item.get("participants"),
                thread_key=item.get("thread_key"),
                external_id=item.get("external_id"),
                contact_id=payload.contact_id,
                lead_id=payload.lead_id,
            )
            stored.append(
                CapturedActivity(
                    id=row.id,
                    created=created,
                    channel=row.channel,
                    subject=row.subject,
                    occurred_at=row.occurred_at,
                    contact_id=row.contact_id,
                    lead_id=row.lead_id,
                )
            )
    except ActivityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return stored


@router.get("", response_model=List[CapturedActivity])
def list_activities(
    contact_id: Optional[int] = Query(None, ge=1),
    lead_id: Optional[int] = Query(None, ge=1),
    limit: int = Query(25, ge=1, le=25),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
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
