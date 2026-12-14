# app/api/inbox_search.py
"""
Search across what customers said.

A separate route from the thread list because it answers a different question:
the list is "who is waiting", this is "who mentioned the delivery date". Both
are reads, so a viewer may search: everything this returns is a thread they
could already open, and the query is scoped to their own workspace.
"""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.authentication.deps import get_current_user
from app.core.permissions import require_viewer
from app.database import get_db
from app.models.auth import User
from app.services import message_search

router = APIRouter()

#: Below this the query is too broad to be useful, and every keystroke would hit
#: the database for a word that matches everything.
MIN_QUERY = 2


class MessageHitRow(BaseModel):
    """A matched message, and enough to open the conversation on it."""

    message_id: int
    conversation_id: int
    customer_number: Optional[str] = None
    snippet: str
    created_at: Optional[datetime] = None


@router.get("/search", response_model=List[MessageHitRow])
def search_messages(
    q: str = Query("", description="What the customer said. Two characters or more."),
    limit: int = Query(5, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    The newest messages in this workspace that match, newest first.

    An empty answer is an answer: a query too short to mean anything, or one
    that matched nothing, returns an empty list rather than an error, so the
    caller can say "no message matches" instead of showing a blank panel.
    """
    if len(q.strip()) < MIN_QUERY:
        return []

    hits = message_search.search(
        db, tenant_id=current_user.tenant_id, query=q, limit=limit
    )
    return [
        MessageHitRow(
            message_id=hit.message_id,
            conversation_id=hit.conversation_id,
            customer_number=hit.customer_number,
            snippet=hit.snippet,
            created_at=hit.created_at,
        )
        for hit in hits
    ]
