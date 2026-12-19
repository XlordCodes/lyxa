# --- app/api/chat.py ---
from datetime import datetime
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.database import get_db 
from app.services import inbound_media
from app.services import file_store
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

class MediaOut(BaseModel):
    """
    The file that came with a message, and what became of it.

    ``state`` is the part that matters to a reader: ``stored`` means the file is
    here, ``too_large`` and ``failed`` mean it is not, and ``detail`` says why in
    a sentence the workspace can act on. A message whose file is not here still
    says a file was sent - that is a different fact from a message with no file.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    mime_type: Optional[str] = None
    byte_size: Optional[int] = None
    filename: Optional[str] = None
    state: str
    detail: Optional[str] = None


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
    media: Optional[MediaOut] = None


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

@router.get("/media/{media_id}")
def download_media(
    media_id: int,
    current_user: User = Depends(require_viewer()),
    db: Session = Depends(get_db),
):
    """
    The file a customer sent, for the workspace that received it.

    An image or a voice note is served with its own type so the thread can show
    it and play it; everything else - a document, a video - is served as a
    download with the name the customer's file had. In every case the browser is
    told not to sniff the type and the response is sandboxed into its own opaque
    origin, because the file is one a stranger chose.
    """
    try:
        row, content = inbound_media.open_for_read(db, current_user.tenant_id, media_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    mime_type = (row.mime_type or "").lower()
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox",
        "Cache-Control": "private, no-store",
    }

    if mime_type in inbound_media.INLINE_TYPES:
        return Response(content=content, media_type=mime_type, headers=headers)

    headers["Content-Disposition"] = file_store.content_disposition(row.filename or "file")
    return Response(content=content, media_type="application/octet-stream", headers=headers)
