# --- app/api/chat.py ---
from datetime import datetime
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.database import get_db 
from app.services.chat_service import ChatService
from app.models import Conversation, ChatMessage, User
# Import the Auth Dependency to lock down the endpoints
from app.core.permissions import require_viewer

router = APIRouter()

@router.get("/conversations")
def list_conversations(
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer())
):
    """
    Lists active conversations ordered by the most recent message.
    Scoped to the authenticated user's tenant.
    """
    chat_svc = ChatService(db)
    conversations = chat_svc.list_conversations(
        tenant_id=current_user.tenant_id,
        skip=skip,
        limit=limit
    )
    return conversations

class ChatMessageOut(BaseModel):
    """One message as the thread shows it. A new column has to be added here
    before anyone can read it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    conversation_id: Optional[int] = None
    message_id: Optional[str] = None
    from_number: Optional[str] = None
    text: Optional[str] = None
    message_type: Optional[str] = None
    language: Optional[str] = None
    intent: Optional[str] = None
    sentiment: Optional[str] = None
    created_at: Optional[datetime] = None


class ChatPage(BaseModel):
    """A page of a thread, newest first, with the cursor for the one before it."""

    items: List[ChatMessageOut]
    next_before: Optional[int] = None


@router.get("/conversations/{cid}", response_model=ChatPage)
def get_messages(
    cid: int, 
    limit: int = Query(50, ge=1, le=200),
    before: Optional[int] = Query(None, description="Return messages older than this id"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer())
):
    """
    One page of message history for a conversation, newest first.

    Scoped to the authenticated user's tenant. The cursor is a message id, so a
    thread longer than one page can be read backwards without duplicates or
    gaps, which is what the fifty-message limit used to hide.
    """
    service = ChatService(db)
    try:
        service.get_conversation(current_user.tenant_id, cid)
    except ValueError:
        raise HTTPException(status_code=404, detail="Conversation not found")

    rows, next_before = service.list_conversation(
        current_user.tenant_id, cid, limit=limit, before=before
    )
    return ChatPage(
        items=[ChatMessageOut.model_validate(row) for row in rows],
        next_before=next_before,
    )