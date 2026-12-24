# app/api/notifications.py
"""
The bell: what happened, for the person it happened to.

Every route here answers only about the caller's own notifications. There is no
"list the workspace's notifications" route, because a notification is addressed
to one person and a colleague reading it is the same mistake as reading their
mail.
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.permissions import require_viewer
from app.database import get_db
from app.models.auth import User
from app.services import notifications as service

router = APIRouter(prefix="/notifications", tags=["Notifications"])


class NotificationOut(BaseModel):
    """One row on the bell. Nothing here is free-form: a new column has to be
    added to this model before a person can see it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    title: str
    body: Optional[str] = None
    link: Optional[str] = None
    read_at: Optional[datetime] = None
    created_at: datetime


class NotificationList(BaseModel):
    items: List[NotificationOut]
    unread_count: int


class ReadAllResult(BaseModel):
    marked_read: int


@router.get("", response_model=NotificationList)
def list_notifications(
    limit: int = Query(20, ge=1, le=100),
    before: Optional[int] = Query(None, description="Return rows older than this id"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """Newest first, with the unread count the bell badge shows."""
    rows = service.list_for(
        db,
        tenant_id=current_user.tenant_id,
        user_id=current_user.id,
        limit=limit,
        before=before,
    )
    return NotificationList(
        items=[NotificationOut.model_validate(row) for row in rows],
        unread_count=service.unread_count(
            db, tenant_id=current_user.tenant_id, user_id=current_user.id
        ),
    )


@router.post("/read-all", response_model=ReadAllResult)
def mark_all_read(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """Mark every unread notification of the caller's own read, and say how many there were."""
    marked = service.mark_all_read(
        db, tenant_id=current_user.tenant_id, user_id=current_user.id
    )
    return ReadAllResult(marked_read=marked)


@router.post("/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_read(
    notification_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    Mark one notification read.

    A notification that is not the caller's own is not found, not forbidden: a
    403 would confirm the id exists in this workspace.
    """
    found = service.mark_read(
        db,
        tenant_id=current_user.tenant_id,
        user_id=current_user.id,
        notification_id=notification_id,
    )
    if not found:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found"
        )
