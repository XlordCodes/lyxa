# app/api/followup.py
"""
The follow-up queue, read and dismissed.

Reads are open to any authenticated role: this is the inbox, and a viewer may
read it - except for the owes-money list, which is invoice numbers and balances
and so follows the invoice routes' rule that a viewer sees no amounts. Dismissing is a write, so it needs a member - and it changes nothing
about the customer, only whether the row is shown for a while.
"""
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.authentication.deps import get_current_user
from app.core.permissions import require_member, require_viewer
from app.core.roles import ROLE_VIEWER
from app.database import get_db
from app.models.auth import User
from app.models.chat import Conversation
from app.models.followup import FollowupDismissal
from app.services import followup_queue

router = APIRouter()


class QueueRowOut(BaseModel):
    kind: str
    conversation_id: int
    customer_number: Optional[str] = None
    contact_id: Optional[int] = None
    contact_name: Optional[str] = None
    last_message_at: Optional[datetime] = None
    reason: str
    invoice_id: Optional[int] = None
    amount_due: Optional[str] = None


class QueueOut(BaseModel):
    counts: Dict[str, int]
    lists: Dict[str, List[QueueRowOut]]


class DismissIn(BaseModel):
    kind: str = Field(..., description="Which list the row is in: needs_reply, owes_money or waiting")
    conversation_id: int
    days: int = Field(7, ge=1, le=90, description="How long to hide the row for")


class DismissedOut(BaseModel):
    kind: str
    conversation_id: int
    dismissed_until: datetime


@router.get("/followups", response_model=QueueOut)
def read_queue(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    The three lists, computed on every read, with live dismissals applied.

    Nothing is stored per row: a queue that needed a writer would be wrong the
    moment a message arrived, and it would be one more thing to keep in step.
    """
    # Read-only does not include money: a viewer gets no owes-money list, the
    # same rule the invoice routes apply by returning a summary with no amounts.
    role = current_user.role.name if current_user.role else None
    lists = followup_queue.build(
        db, current_user.tenant_id, include_money=role != ROLE_VIEWER
    )
    now = datetime.now(timezone.utc)
    live = {
        (d.kind, d.conversation_id)
        for d in db.query(FollowupDismissal).filter(
            FollowupDismissal.tenant_id == current_user.tenant_id,
            FollowupDismissal.dismissed_until > now,
        )
    }
    for kind, rows in lists.items():
        lists[kind] = [row for row in rows if (row.kind, row.conversation_id) not in live]

    return QueueOut(
        counts=followup_queue.counts(lists),
        lists={
            kind: [QueueRowOut(**row.as_dict()) for row in rows]
            for kind, rows in lists.items()
        },
    )


@router.post("/followups/dismiss", response_model=DismissedOut, status_code=status.HTTP_200_OK)
def dismiss_row(
    payload: DismissIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Hide one row for a period. The conversation, the invoice and the messages are
    untouched: this records a person's judgement, not a change to the customer.
    """
    if payload.kind not in followup_queue.KIND_ORDER:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"kind must be one of {sorted(followup_queue.KIND_ORDER)}",
        )

    # The thread has to be this workspace's own, and a thread that is not is
    # answered exactly like one that does not exist: a dismissal names a
    # conversation, so a 404 here would otherwise say which ids are real.
    conversation = (
        db.query(Conversation)
        .filter(
            Conversation.id == payload.conversation_id,
            Conversation.tenant_id == current_user.tenant_id,
        )
        .first()
    )
    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found."
        )

    until = datetime.now(timezone.utc) + timedelta(days=payload.days)
    row = (
        db.query(FollowupDismissal)
        .filter(
            FollowupDismissal.tenant_id == current_user.tenant_id,
            FollowupDismissal.kind == payload.kind,
            FollowupDismissal.conversation_id == payload.conversation_id,
        )
        .first()
    )
    if row is None:
        row = FollowupDismissal(
            tenant_id=current_user.tenant_id,
            kind=payload.kind,
            conversation_id=payload.conversation_id,
            dismissed_until=until,
            dismissed_by=current_user.id,
        )
        db.add(row)
    else:
        row.dismissed_until = until
        row.dismissed_by = current_user.id

    db.commit()
    db.refresh(row)
    return DismissedOut(
        kind=row.kind, conversation_id=row.conversation_id, dismissed_until=row.dismissed_until
    )
