# app/api/messages.py
"""
Module: Messages API Router
Context: Pod C - Interface Layer.

Exposes REST endpoints for browsing message history and manually sending/logging messages.
Delegates all business logic to ChatService to ensure AI processing (NLP/Embeddings) occurs.
"""

from typing import List, Literal, Optional
from datetime import datetime
from fastapi import APIRouter, Header, HTTPException, Depends, Query, status
from sqlalchemy.orm import Session
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.database import get_db
from app.core.errors import internal_error
from app.models.auth import User
from app.core.permissions import require_member, require_viewer
from app.services import idempotency
from app.services.chat_service import ChatService

router = APIRouter()

# --- Pydantic Schemas ---

# The types this endpoint accepts. It used to take any string, so
# "message_type": "notarealtype" was stored and answered 201: a success for
# something the rest of the system cannot interpret.
MessageType = Literal[
    "text",
    "image",
    "audio",
    "video",
    "document",
    "sticker",
    "location",
    "template",
    "outgoing_text",
]


class MessageIn(BaseModel):
    """
    Payload for creating a new message manually via API.
    """
    from_number: str = Field(
        ...,
        max_length=32,
        description="The sender's phone number (E.164 format)",
    )
    text: str = Field(..., description="The content of the message")
    message_type: MessageType = Field(
        default="text",
        description="One of the message types this system knows how to handle.",
    )

    @field_validator("from_number")
    @classmethod
    def _valid_number(cls, value: str) -> str:
        """
        One spelling of the number, computed here rather than stored as typed.

        This checked the shape of what was typed and stored it unchanged, so
        "91 96000 00001" was refused with "Some fields need fixing" while
        "919600000001" and "+919600000001" opened two different threads for one
        person, and "09600000001" opened a third. The number is resolved to one
        canonical form and the message goes into that person's conversation, or
        it is refused with a sentence that says what to type instead.
        """
        from app.core.phones import PhoneRefused, mobile_phone

        try:
            return mobile_phone(value)
        except PhoneRefused as refused:
            raise ValueError(str(refused))
    
    # Note: We do not accept 'contact_id' directly anymore. 
    # The system automatically links messages to a Conversation based on 'from_number'.

class MessageOut(BaseModel):
    """
    Response model for a message.
    Maps to the 'ChatMessage' AI-native model.
    """
    id: int
    from_number: Optional[str] = None
    text: Optional[str] = None
    message_type: str = "text"
    
    # AI Metadata (Optional display)
    intent: Optional[str] = "unclassified"
    sentiment: Optional[str] = "neutral"
    
    created_at: datetime
    
    model_config = ConfigDict(from_attributes=True)

# --- Dependency Injection ---

def get_service(db: Session = Depends(get_db)) -> ChatService:
    """
    Factory to create the ChatService with the current DB session.
    """
    return ChatService(db)

# --- Endpoints ---

@router.get("/messages", response_model=List[MessageOut])
def get_messages(
    from_number: Optional[str] = Query(None, description="Filter by sender number"),
    message_type: Optional[str] = Query(None, description="Filter by message type (e.g., text, image)"),
    limit: int = Query(50, ge=1, le=500),
    service: ChatService = Depends(get_service),
    current_user: User = Depends(require_viewer())
):
    """
    Fetch message history with optional filters.
    
    - Returns: List of AI-ready 'ChatMessage' objects.
    """
    return service.list_messages(
        tenant_id=current_user.tenant_id,
        from_number=from_number, 
        message_type=message_type, 
        limit=limit
    )

@router.get("/messages/{message_id}", response_model=MessageOut)
def get_message(
    message_id: int, 
    service: ChatService = Depends(get_service),
    current_user: User = Depends(require_viewer())
):
    """
    Get a single message by ID.
    """
    try:
        return service.get_message(current_user.tenant_id, message_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Message not found")

@router.post("/messages", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
def create_message(
    message: MessageIn,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    service: ChatService = Depends(get_service),
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db),
):
    """
    Manually inject a message into the system.
    
    **CRITICAL:** This uses `save_incoming()`, which ensures:
    1. A Conversation is created/found.
    2. NLP analysis runs (Intent/Sentiment).
    3. Background Celery tasks are triggered (AI Embedding).
    """
    # A retry with the same key is answered with the first message instead of
    # writing a second one. Without a key the route behaves as it always did.
    try:
        stored = idempotency.reserve(
            db, current_user.tenant_id, idempotency_key, "POST /v1/api/messages", message.model_dump()
        )
    except idempotency.IdempotencyConflict as conflict:
        raise HTTPException(status_code=409, detail=str(conflict))
    if stored is not None:
        return stored

    try:
        created = service.save_incoming(
            tenant_id=current_user.tenant_id,
            from_number=message.from_number,
            text=message.text,
            message_type=message.message_type
        )
        answer = MessageOut.model_validate(created).model_dump(mode="json")
        idempotency.complete(db, current_user.tenant_id, idempotency_key, 201, answer)
        return created
    except Exception as e:
        idempotency.release(db, current_user.tenant_id, idempotency_key)
        # The cause goes to the log under the request id, not to the caller.
        raise internal_error(
            "save incoming message",
            e,
            message="We could not save that message. Nothing was changed.",
        )

@router.delete("/messages/{message_id}")
def delete_message(
    message_id: int, 
    service: ChatService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Hard delete a message.
    """
    try:
        service.delete_message(current_user.tenant_id, message_id)
        return {"status": "deleted"}
    except ValueError:
        raise HTTPException(status_code=404, detail="Message not found")