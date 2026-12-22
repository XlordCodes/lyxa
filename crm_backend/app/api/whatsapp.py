# app/api/whatsapp.py
"""
Module: WhatsApp API
Context: Pod C - Integrations

Exposes endpoints to send WhatsApp messages.
Delegates actual transmission logic to the robust 'whatsapp_client'.

SECURITY: All endpoints require JWT authentication.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Any, Dict, Literal
from fastapi import APIRouter, Header, HTTPException, status, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

# Import the unified client we just created
from app.integrations.whatsapp_client import WhatsAppAPIError, whatsapp_client
from app.services import whatsapp_gate
from app.core.errors import internal_error
from app.core.permissions import require_member
from app.services.consent_service import ConsentRefused, ConsentService
from app.services import send_quota, send_throttle
from app.services.idempotency import IdempotencyConflict, complete, release, reserve
from app.models.auth import User
from sqlalchemy.orm import Session
from app.database import get_db
from app.services.channel_credentials import (
    CredentialsNotConfigured,
    whatsapp_credentials,
)
from app.services.whatsapp_template_service import (
    TemplateError,
    WhatsAppTemplateService,
)

# The send call can fail after the provider already accepted the message, so the
# only true thing to say is that we could not confirm it.
WHATSAPP_UNCERTAIN = (
    "We could not confirm the WhatsApp message was sent. "
    "Check the conversation before resending."
)


#: Meta's code for a message it could not deliver because the recipient has no
#: WhatsApp account on that number. Everything else is Meta's own vocabulary, and
#: the person sending does not read Meta's vocabulary - they read ours. The
#: refusal sentence and the note on the customer record live in whatsapp_gate so
#: every sending route says the same thing.
NOT_ON_WHATSAPP = whatsapp_gate.NOT_ON_WHATSAPP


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


# The send gate lives in one place now that a second route sends free-form
# messages. These names stay so the routes below read as they did.
from app.services.whatsapp_gate import (  # noqa: E402
    CUSTOMER_SERVICE_WINDOW,
    WINDOW_CLOSED,
    note_the_number as _note_the_number,
    require_consent as _require_consent,
    require_consent_for_free_text as _require_consent_for_free_text,
    require_open_window as _require_open_window,
    send_refusal as _send_refusal,
)

logger = logging.getLogger(__name__)


class WhatsAppStatusOut(BaseModel):
    """Whether this workspace can send at all, and why not when it cannot."""

    configured: bool
    reason: Optional[str] = None


class WhatsAppTemplateIn(BaseModel):
    """A template as the workspace writes it, before Meta has seen it."""

    name: str = Field(..., description="Lower case letters, digits and underscores")
    language: str = Field(default="en_US", description="Language code, e.g. en_US")
    category: str = Field(..., description="MARKETING, UTILITY or AUTHENTICATION")
    components: List[Dict[str, Any]] = Field(
        ...,
        description="Meta's component objects: a BODY is required, with example values for any {{n}} variable",
    )


class WhatsAppTemplateOut(BaseModel):
    """A template, with what Meta last said about it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    language: str
    category: str
    status: str
    components: List[Dict[str, Any]]
    meta_template_id: Optional[str] = None
    rejection_reason: Optional[str] = None
    submitted_at: Optional[datetime] = None
    last_synced_at: Optional[datetime] = None


class TemplateSyncOut(BaseModel):
    checked: int
    updated: int


def _template_error(exc: TemplateError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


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

@router.get("/whatsapp/templates", response_model=List[WhatsAppTemplateOut])
def list_whatsapp_templates(
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db),
):
    """
    This workspace's templates, with the status Meta reports and, when it
    refused one, Meta's reason in its own words.
    """
    return WhatsAppTemplateService(db).list(current_user.tenant_id)


@router.post(
    "/whatsapp/templates",
    response_model=WhatsAppTemplateOut,
    status_code=status.HTTP_201_CREATED,
)
def create_whatsapp_template(
    payload: WhatsAppTemplateIn,
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db),
):
    """
    Write a template draft.

    Nothing is sent to Meta here: a draft is a thing a person reviews before it
    costs a review cycle. Submit it when it reads right.
    """
    try:
        return WhatsAppTemplateService(db).create_draft(
            tenant_id=current_user.tenant_id,
            name=payload.name,
            category=payload.category,
            components=payload.components,
            language=payload.language,
            user_id=current_user.id,
        )
    except TemplateError as exc:
        raise _template_error(exc)


@router.post("/whatsapp/templates/sync", response_model=TemplateSyncOut)
async def sync_whatsapp_templates(
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db),
):
    """
    Read the workspace's templates back from Meta.

    Approval is not instant, so this is what turns PENDING into APPROVED or
    REJECTED. It updates only the templates this workspace created.
    """
    try:
        return await WhatsAppTemplateService(db).sync(current_user.tenant_id)
    except TemplateError as exc:
        raise _template_error(exc)


@router.post("/whatsapp/templates/{template_id}/submit", response_model=WhatsAppTemplateOut)
async def submit_whatsapp_template(
    template_id: int,
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db),
):
    """
    Submit a draft, or a rejected template after editing it, to Meta for review.
    """
    try:
        return await WhatsAppTemplateService(db).submit(current_user.tenant_id, template_id)
    except TemplateError as exc:
        raise _template_error(exc)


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
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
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
    send_throttle.check(current_user.tenant_id, payload.to)
    # The day's allowance is the workspace's, not a campaign's: a hand-sent
    # template spends the same allowance a campaign does.
    send_quota.check(current_user.tenant_id, 1)

    endpoint = "POST /v1/api/whatsapp/send-template"
    try:
        stored = reserve(db, current_user.tenant_id, idempotency_key, endpoint, payload.model_dump())
    except IdempotencyConflict as conflict:
        raise HTTPException(status_code=409, detail=str(conflict))
    if stored is not None:
        return stored

    # A template this workspace has registered has to be approved before it can
    # be sent. One it has not registered is left to Meta: workspaces that were
    # sending before templates were stored here keep working, and Meta still
    # refuses anything it does not know.
    registered = WhatsAppTemplateService(db).find(
        current_user.tenant_id, payload.template_name, payload.language_code
    )
    if registered is not None and registered.status != "APPROVED":
        reason = registered.rejection_reason or "Meta has not approved it yet."
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Template '{registered.name}' is {registered.status}, so WhatsApp will not "
                f"deliver it. {reason}"
            ),
        )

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
        
        # Counted here, after the provider took it: the allowance is for messages
        # actually sent, so a refusal must not spend one.
        send_quota.record(current_user.tenant_id)

        # An accepted template is an accepted send: the number received it, so
        # the record says so rather than keeping an older "not on WhatsApp".
        # The field here is `to`, not `to_number` - the first version of this
        # read the wrong one, and three template tests caught it.
        try:
            whatsapp_gate.record_whatsapp_state(
                db,
                current_user.tenant_id,
                payload.to,
                whatsapp_gate.WHATSAPP_ON,
                cause="WhatsApp accepted a template sent to this number.",
            )
        except Exception as exc:
            logger.warning("Could not record the WhatsApp state for %s: %s", payload.to, exc)
            db.rollback()

        answer = {
            "status": "sent", 
            "provider_response": response
        }
        complete(db, current_user.tenant_id, idempotency_key, 200, answer)
        return answer

    except HTTPException:
        release(db, current_user.tenant_id, idempotency_key)
        raise
    except WhatsAppAPIError as e:
        # Meta's own sentence, because it is the only thing that says what to
        # fix. A refusal is the caller's to correct; anything else is ours.
        logger.warning("WhatsApp refused the template send: %s (code %s)", e.message, e.code)
        _note_the_number(db, current_user.tenant_id, payload.to_number, e)
        release(db, current_user.tenant_id, idempotency_key)
        if e.status_code is not None and 400 <= e.status_code < 500:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=_send_refusal(payload.to_number, e),
            )
        raise internal_error("send WhatsApp template", e, message=WHATSAPP_UNCERTAIN)
    except Exception as e:
        logger.error(f"WhatsApp API Error: {str(e)}")
        release(db, current_user.tenant_id, idempotency_key)
        raise internal_error(
            "send WhatsApp template",
            e,
            message=WHATSAPP_UNCERTAIN,
        )

@router.post("/whatsapp/send-text", status_code=status.HTTP_200_OK)
async def send_whatsapp_text(
    payload: WhatsAppTextSendIn,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    current_user: User = Depends(require_member()),
    db: Session = Depends(get_db)
):
    """
    Sends a plain text WhatsApp message and logs it to the database.

    A retry with the same Idempotency-Key is answered with the first response
    instead of sending the customer a second message.
    """
    endpoint = "POST /v1/api/whatsapp/send-text"
    try:
        stored = reserve(db, current_user.tenant_id, idempotency_key, endpoint, payload.model_dump())
    except IdempotencyConflict as conflict:
        raise HTTPException(status_code=409, detail=str(conflict))
    if stored is not None:
        return stored

    try:
        try:
            creds = whatsapp_credentials(db, current_user.tenant_id)
        except CredentialsNotConfigured as e:
            raise HTTPException(status_code=400, detail=str(e))

        # A reply inside the customer service window needs no opt-in; a
        # marketing message still does. Both are asked here, not in the route.
        _require_consent_for_free_text(db, current_user.tenant_id, payload.to_number, payload.purpose)
        _require_open_window(db, current_user.tenant_id, payload.to_number)
        # One conversation has one budget per minute: a loop, a stuck worker or
        # an impatient hand must not send this person forty messages.
        send_throttle.check(current_user.tenant_id, payload.to_number)
        send_quota.check(current_user.tenant_id, 1)

        response = await whatsapp_client.send_text_message(
            phone_number_id=creds.phone_number_id,
            access_token=creds.access_token,
            to_phone=payload.to_number,
            message=payload.message
        )
        
        send_quota.record(current_user.tenant_id)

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
        
        # A 2xx with nothing to confirm is not a sent message. The provider
        # answered, but no message id means nothing was accepted on their side,
        # and "sent" on that basis is the product claiming something it does not
        # know. The row stays, marked unconfirmed, so the person can resend.
        if msg_id is None:
            answer = {
                "status": "unconfirmed",
                "provider_response": response,
                "message_id": msg.id,
                "message": (
                    "WhatsApp accepted the request but did not confirm a message id, so "
                    "this cannot be called sent. Check the conversation before resending."
                ),
            }
            complete(db, current_user.tenant_id, idempotency_key, 202, answer)
            return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=answer)

        # An accepted send is proof the number is on WhatsApp, the same way a
        # message that arrives is: whatsapp_gate's own rule. Without this, a
        # number somebody fixed keeps the "not on WhatsApp" warning until the
        # customer happens to write in, which is the warning being wrong about
        # the present because nobody told it about the past.
        try:
            whatsapp_gate.record_whatsapp_state(
                db,
                current_user.tenant_id,
                payload.to_number,
                whatsapp_gate.WHATSAPP_ON,
                cause="WhatsApp accepted a message sent to this number.",
            )
        except Exception as exc:  # never fail a sent message over a label
            logger.warning("Could not record the WhatsApp state for %s: %s", payload.to_number, exc)
            db.rollback()

        answer = {
            "status": "sent",
            "provider_response": response,
            "message_id": msg.id
        }
        complete(db, current_user.tenant_id, idempotency_key, 200, answer)
        return answer
    except HTTPException:
        # A refusal is a finished answer, not a crash: the key stays claimed so a
        # retry gets the same refusal instead of a second attempt.
        release(db, current_user.tenant_id, idempotency_key)
        raise
    except WhatsAppAPIError as e:
        logger.warning("WhatsApp refused the text send: %s (code %s)", e.message, e.code)
        _note_the_number(db, current_user.tenant_id, payload.to_number, e)
        release(db, current_user.tenant_id, idempotency_key)
        if e.status_code is not None and 400 <= e.status_code < 500:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=_send_refusal(payload.to_number, e),
            )
        raise internal_error("send WhatsApp text", e, message=WHATSAPP_UNCERTAIN)
    except Exception as e:
        logger.error(f"WhatsApp API Error: {str(e)}")
        release(db, current_user.tenant_id, idempotency_key)
        raise internal_error(
            "send WhatsApp text",
            e,
            message=WHATSAPP_UNCERTAIN,
        )

