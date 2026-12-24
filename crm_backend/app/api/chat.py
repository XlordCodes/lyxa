"""
The inbox: the threads a workspace has, the messages in each, and the media in them.

A thread is keyed by the customer's number and carries the contact that number
belongs to when the workspace has one. Inbound media is downloaded by a worker
rather than during the webhook, so the download route answers with what the store
holds now, and the retry route queues another attempt instead of waiting for the
provider inside the request.
"""

# --- app/api/chat.py ---
import logging
from datetime import datetime
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.database import get_db 
from app.services import contact_identity, inbound_media
from app.services import file_store
from app.services.file_store import FileRefused
from app.tasks.whatsapp_tasks import fetch_inbound_media
from app.services.chat_service import ChatService
from app.services.consent_service import ConsentService
from app.models import Conversation, ChatMessage, User
# Import the Auth Dependency to lock down the endpoints
from app.core.permissions import require_member, require_viewer

router = APIRouter()
logger = logging.getLogger(__name__)

class ConversationOut(BaseModel):
    """A thread as the inbox names it: the number, and who that number is."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: Optional[int] = None
    customer_number: Optional[str] = None
    created_at: Optional[datetime] = None
    last_message_at: Optional[datetime] = None
    #: Null when no contact in this workspace holds this number.
    contact_id: Optional[int] = None
    contact_name: Optional[str] = None


@router.get("/conversations", response_model=List[ConversationOut])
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
    identities = contact_identity.identities_for(
        db, current_user.tenant_id, [convo.customer_number for convo in conversations]
    )
    rows = []
    for convo in conversations:
        contact = contact_identity.identity_of(identities, convo.customer_number)
        rows.append(
            ConversationOut(
                id=convo.id,
                tenant_id=convo.tenant_id,
                customer_number=convo.customer_number,
                created_at=convo.created_at,
                last_message_at=convo.last_message_at,
                contact_id=contact[0] if contact else None,
                contact_name=contact[1] if contact else None,
            )
        )
    return rows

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
    #: What the provider last said about this customer's number: 'on', 'not_on',
    #: or null when nothing has said either way. Carried with the thread so the
    #: header can warn before somebody types a message that cannot arrive.
    whatsapp_state: Optional[str] = None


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

    conversation = service.get_conversation(current_user.tenant_id, cid)
    contact = ConsentService(db).find_contact(current_user.tenant_id, conversation.customer_number)

    return ChatPage(
        items=[ChatMessageOut.model_validate(row) for row in rows],
        next_before=next_before,
        whatsapp_state=contact.whatsapp_state if contact is not None else None,
    )

class MediaStateOut(BaseModel):
    """
    What became of one file, and nothing else.

    The thread polls this while a fetch is in flight. It exists so the poll does
    not ask for the whole message list again: the question is one row's state,
    and a thread of two hundred messages is a lot of answer to a small question -
    multiplied by every open inbox, every few seconds.
    """

    id: int
    state: str
    detail: Optional[str] = None


@router.get("/media/{media_id}/state", response_model=MediaStateOut)
def media_state(
    media_id: int,
    current_user: User = Depends(require_viewer()),
    db: Session = Depends(get_db),
):
    """
    One file's state, for the thread that is waiting on it.

    A fetch that is in flight is the only thing that polls this, and it stops as
    soon as the row is stored, failed or too large. Another workspace's id is the
    same 404 as an id that never existed, which is the answer every other route
    gives and the one that does not confirm the row exists.
    """
    row = inbound_media.find(db, current_user.tenant_id, media_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no file with that id in this workspace")
    return MediaStateOut(id=row.id, state=row.state, detail=row.detail)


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


@router.post("/media/{media_id}/retry", response_model=MediaOut, status_code=status.HTTP_202_ACCEPTED)
def retry_media_fetch(
    media_id: int,
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db),
):
    """
    Ask for a file again, because a fetch that failed is not a file that is gone.

    The provider keeps a media id fetchable for seven days, so a download that
    failed on a bad minute is retryable for most of a week. The row goes back to
    pending and the worker is asked again; the thread shows the same bubble move
    from "could not be retrieved" to the photo or the player.

    A queue that is down is not a 500 and it is not success either. The answer is
    503 with a sentence, and the row goes back to failed rather than staying
    pending: nothing is holding the fetch, and a pending row that nothing will
    ever pick up reads as progress when it is the opposite. Failed keeps the
    button pressable, which is the true state of the file.
    """
    try:
        row = inbound_media.retry_fetch(db, current_user.tenant_id, media_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except FileRefused as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))

    try:
        fetch_inbound_media.delay(current_user.tenant_id, row.id)
    except Exception as exc:  # the queue is its own failure, not the request's
        logger.error(
            "Could not queue the retry for media %s in workspace %s: %s",
            row.id, current_user.tenant_id, exc,
        )
        # Saying "queued" here was a lie the docstring itself promised not to
        # tell: the route answered 202 with a success body, the row sat pending,
        # and nothing was ever going to pick it up.
        row = inbound_media.mark_queue_unavailable(db, current_user.tenant_id, row.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=row.detail or inbound_media.queue_unavailable_sentence(),
        )

    return MediaOut.model_validate(row)
