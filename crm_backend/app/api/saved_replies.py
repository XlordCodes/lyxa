# app/api/saved_replies.py
"""
Canned answers: the workspace's own text, offered in the reply box.

Nothing here sends anything. A member inserts one into the box and edits it; the
send stays the ordinary send with its consent and window checks. Reads are open to
any role because reading a canned answer is reading the workspace's own text, and
every write is a member's.
"""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.authentication.deps import get_current_user
from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.models.saved_reply import SavedReply

router = APIRouter()


class SavedReplyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    body: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class SavedReplyDeleted(BaseModel):
    """Typed rather than a bare dict, so a new column cannot leak by default."""

    status: str


class SavedReplyIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=80)
    body: str = Field(..., min_length=1)


@router.get("", response_model=List[SavedReplyOut])
def list_saved_replies(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """Everything this workspace has saved, newest first."""
    return (
        db.query(SavedReply)
        .filter(SavedReply.tenant_id == current_user.tenant_id)
        .order_by(SavedReply.title)
        .all()
    )


@router.post("", response_model=SavedReplyOut, status_code=status.HTTP_201_CREATED)
def create_saved_reply(
    payload: SavedReplyIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Add a reply to the workspace's list, written by whoever added it."""
    reply = SavedReply(
        tenant_id=current_user.tenant_id,
        title=payload.title.strip(),
        body=payload.body,
        created_by=current_user.id,
    )
    db.add(reply)
    db.commit()
    db.refresh(reply)
    return reply


@router.patch("/{saved_reply_id}", response_model=SavedReplyOut)
def update_saved_reply(
    saved_reply_id: int,
    payload: SavedReplyIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Change the title and the body. Another workspace's id is answered as not found."""
    reply = (
        db.query(SavedReply)
        .filter(SavedReply.id == saved_reply_id, SavedReply.tenant_id == current_user.tenant_id)
        .first()
    )
    if reply is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved reply not found")
    reply.title = payload.title.strip()
    reply.body = payload.body
    db.add(reply)
    db.commit()
    db.refresh(reply)
    return reply


@router.delete("/{saved_reply_id}", response_model=SavedReplyDeleted, status_code=status.HTTP_200_OK)
def delete_saved_reply(
    saved_reply_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Remove a reply from the list. Messages already sent from it are untouched."""
    reply = (
        db.query(SavedReply)
        .filter(SavedReply.id == saved_reply_id, SavedReply.tenant_id == current_user.tenant_id)
        .first()
    )
    if reply is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved reply not found")
    db.delete(reply)
    db.commit()
    return SavedReplyDeleted(status="deleted")
