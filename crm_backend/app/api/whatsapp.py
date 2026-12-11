# app/api/whatsapp.py
"""
Module: WhatsApp API
Context: Pod C - Integrations

Exposes endpoints to send WhatsApp messages.
Delegates actual transmission logic to the robust 'whatsapp_client'.

SECURITY: All endpoints require JWT authentication.
"""

import logging
from typing import Optional, List, Any, Literal
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel, Field

# Import the unified client we just created
from app.integrations.whatsapp_client import whatsapp_client
from app.core.errors import internal_error
from app.core.permissions import require_member
from app.services.consent_service import ConsentRefused, ConsentService
from app.models.auth import User
from sqlalchemy.orm import Session
from app.database import get_db
from app.services.channel_credentials import (
    CredentialsNotConfigured,
    whatsapp_credentials,
)

# The send call can fail after the provider already accepted the message, so the
# only true thing to say is that we could not confirm it.
WHATSAPP_UNCERTAIN = (
    "We could not confirm the WhatsApp message was sent. "
    "Check the conversation before resending."
)

router = APIRouter()


def _require_consent(db: Session, tenant_id: int, to_number: str, purpose: str) -> None:
    """
    Refuse the send without a basis. A refusal, not a warning.

    A number with no contact is a conversation, not a customer: there is nobody
    to have consented, so only an enquiry reply is possible, and that is the
    route's own business to justify. Everything else needs a recorded yes.
    """
    service = ConsentService(db)
    contact = service.find_contact(tenant_id, to_number)
    if contact is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "No customer record for this number, so there is no consent to send under. "
                "Their own message can be answered from the inbox; a new send needs a customer."
            ),
        )
    if not service.allows(tenant_id, contact.id, "whatsapp", purpose):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(ConsentRefused("whatsapp", purpose, contact.id)))
logger = logging.getLogger(__name__)


class WhatsAppStatusOut(BaseModel):
    """Whether this workspace can send at all, and why not when it cannot."""

    configured: bool
    reason: Optional[str] = None


@router.get("/whatsapp/status", response_model=WhatsAppStatusOut)
def whatsapp_status(
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db),
):
    """
    Can this workspace send from a number of its own?

    The reply box needs the answer before someone types: a send that the server
    is going to refuse should be a disabled box with a reason, not a message
    that vanishes. Members can read this; only admins can change credentials.
    """
    try:
        whatsapp_credentials(db, current_user.tenant_id)
    except CredentialsNotConfigured as e:
        return WhatsAppStatusOut(configured=False, reason=str(e))
    return WhatsAppStatusOut(configured=True)

class WhatsAppTemplateSendIn(BaseModel):
    """
    Request schema for sending a template message.
    """
    to: str = Field(..., description="Target WhatsApp number (e.g., '15550123456')")
    template_name: str = Field(..., description="The approved template name (e.g., 'hello_world')")
    language_code: str = Field(default="en_US", description="Template language code")
    
    # Flexible list for template variables (text, currency, etc.)
    parameters: Optional[List[Any]] = Field(default=None, description="List of variable values for the template body")

    # What this message is for. Templates are usually marketing; a template that
    # carries a bill or a dispatch note is service. The send is refused without a
    # record for the purpose.
    purpose: Literal["enquiry", "service", "marketing"] = Field(
        default="service",
        description="Why this message is being sent; the send is refused without consent for it",
    )

class WhatsAppTextSendIn(BaseModel):
    """
    Request schema for sending a plain text message.
    """
    to_number: str = Field(..., description="Target WhatsApp number (e.g., '15550123456')")
    message: str = Field(..., description="The message content to send")
    purpose: Literal["enquiry", "service", "marketing"] = Field(
        default="service",
        description="Why this message is being sent; the send is refused without consent for it",
    )

@router.post("/whatsapp/send-template", status_code=status.HTTP_200_OK)
async def send_whatsapp_template(
    payload: WhatsAppTemplateSendIn,
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db)
):
    """
    Sends a WhatsApp template message.
    
    Uses the asynchronous WhatsApp client to ensure non-blocking I/O
    and automatic retries for transient network failures.
    
    SECURITY: Requires valid JWT authentication, and the message leaves from
    the authenticated user's own workspace number.
    
    Args:
        payload (WhatsAppTemplateSendIn): The template message details.
        current_user (User): The authenticated user making the request.
        
    Returns:
        dict: Status and provider response.
        
    Raises:
        HTTPException 400: If the workspace has no WhatsApp credentials.
        HTTPException 500: If the message fails to send.
    """
    try:
        creds = whatsapp_credentials(db, current_user.tenant_id)
    except CredentialsNotConfigured as e:
        raise HTTPException(status_code=400, detail=str(e))

    _require_consent(db, current_user.tenant_id, payload.to, payload.purpose)

    try:
        # Delegate to the integration client
        # Note: The client handles authentication and URL construction
        response = await whatsapp_client.send_template_async(
            phone_number_id=creds.phone_number_id,
            access_token=creds.access_token,
            to_number=payload.to,
            template_name=payload.template_name,
            language=payload.language_code,
            components=payload.parameters
        )
        
        return {
            "status": "sent", 
            "provider_response": response
        }
        
    except Exception as e:
        logger.error(f"WhatsApp API Error: {str(e)}")
        raise internal_error(
            "send WhatsApp template",
            e,
            message=WHATSAPP_UNCERTAIN,
        )

@router.post("/whatsapp/send-text", status_code=status.HTTP_200_OK)
async def send_whatsapp_text(
    payload: WhatsAppTextSendIn,
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db)
):
    """
    Sends a plain text WhatsApp message and logs it to the database.
    """
    try:
        try:
            creds = whatsapp_credentials(db, current_user.tenant_id)
        except CredentialsNotConfigured as e:
            raise HTTPException(status_code=400, detail=str(e))

        _require_consent(db, current_user.tenant_id, payload.to_number, payload.purpose)

        response = await whatsapp_client.send_text_message(
            phone_number_id=creds.phone_number_id,
            access_token=creds.access_token,
            to_phone=payload.to_number,
            message=payload.message
        )
        
        from app.services.chat_service import ChatService
        from app.models.chat import ChatMessage
        from datetime import datetime, timezone
        
        chat_svc = ChatService(db)
        convo = chat_svc.upsert_conversation(current_user.tenant_id, payload.to_number)
        
        msg_id = None
        if response and isinstance(response, dict):
            messages = response.get("messages", [])
            if messages:
                msg_id = messages[0].get("id")

        msg = ChatMessage(
            tenant_id=current_user.tenant_id,
            conversation_id=convo.id,
            from_number="system",  # Denotes outgoing
            text=payload.message,
            message_id=msg_id,
            message_type="outgoing_text",
            created_at=datetime.now(timezone.utc)
        )
        db.add(msg)
        convo.last_message_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(msg)
        
        return {
            "status": "sent",
            "provider_response": response,
            "message_id": msg.id
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"WhatsApp API Error: {str(e)}")
        raise internal_error(
            "send WhatsApp text",
            e,
            message=WHATSAPP_UNCERTAIN,
        )

