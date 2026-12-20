# app/api/webhooks.py
"""
Module: Webhook Handler
Context: Pod C - Integrations.

Receives, validates, and processes webhooks from WhatsApp (Meta).
Routes incoming data to:
1. ChatService (Module 3): For storing incoming customer messages.
2. StatusService (Module 6): For tracking delivery receipts (Sent/Delivered/Read).

SECURITY HARDENING:
- Timing-attack resistant signature verification using hmac.compare_digest
- Pydantic-based input validation for all incoming payloads
- Text length sanitization to prevent DoS attacks
- Graceful handling of malformed headers and invalid payloads
"""

from fastapi import APIRouter, Request, Header, HTTPException, Depends, Query
from fastapi.responses import PlainTextResponse
import hmac
import hashlib
import json
import logging
from typing import Optional, List, Dict, Any
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field, validator, ValidationError

# --- Core Imports ---
from app.core.client_ip import client_ip as client_ip_of
from app.core.context import set_tenant_id
from app.database import apply_tenant_context, get_db, set_identity_lookup_mode
from app.services import inbound_limit
from app.core.config import settings

# --- Service Imports ---
from app.services import inbound_media
from app.services.chat_service import ChatService
from app.services.status_service import StatusService 
from app.services.consent_service import ConsentService, is_stop_message
from app.tasks.whatsapp_tasks import fetch_inbound_media

router = APIRouter()
logger = logging.getLogger(__name__)

# ============================================================================
# SECURITY CONSTANTS
# ============================================================================
MAX_TEXT_LENGTH = 4096  # Maximum allowed text body length to prevent DoS


# ============================================================================
# PYDANTIC MODELS FOR INPUT VALIDATION
# ============================================================================

class WhatsAppTextContent(BaseModel):
    """Text content within a WhatsApp message."""
    body: str = Field(..., max_length=MAX_TEXT_LENGTH)
    
    @validator('body')
    def sanitize_text(cls, v):
        """Ensure text body doesn't exceed safe limits."""
        if len(v) > MAX_TEXT_LENGTH:
            raise ValueError(f'Text body exceeds maximum length of {MAX_TEXT_LENGTH} characters')
        return v


class WhatsAppMediaContent(BaseModel):
    """
    The file inside an image, audio, video or document message.

    ``id`` is the provider's handle on the file, not a URL: the URL is handed out
    separately, is good for five minutes, and is useless without the workspace's
    token. Only the id is kept, because it is the only part that outlives the
    webhook.
    """

    id: str = Field(..., description="Provider media id")
    mime_type: Optional[str] = None
    filename: Optional[str] = None
    caption: Optional[str] = Field(None, max_length=MAX_TEXT_LENGTH)
    #: True when an audio message is a voice note rather than an audio file.
    voice: Optional[bool] = None


class WhatsAppMessage(BaseModel):
    """
    Validates the structure of an incoming WhatsApp message.
    
    Security: Enforces strict schema validation to prevent malformed data injection.
    """
    id: str = Field(..., description="WhatsApp Message ID (WAMID)")
    type: str = Field(..., description="Message type (text, image, audio, etc.)")
    from_: str = Field(..., alias="from", description="Sender's phone number")
    timestamp: str = Field(..., description="Unix timestamp as string")
    text: Optional[WhatsAppTextContent] = None
    image: Optional[WhatsAppMediaContent] = None
    audio: Optional[WhatsAppMediaContent] = None
    video: Optional[WhatsAppMediaContent] = None
    document: Optional[WhatsAppMediaContent] = None
    
    class Config:
        # Allow 'from' field to be populated from 'from' key in JSON
        populate_by_name = True
    
    @validator('from_')
    def validate_phone_number(cls, v):
        """Basic validation for phone number format."""
        if not v or not v.strip():
            raise ValueError('Phone number cannot be empty')
        # WhatsApp phone numbers are typically numeric with country code
        if not v.replace('+', '').isdigit():
            raise ValueError('Invalid phone number format')
        return v
    
    @validator('type')
    def validate_message_type(cls, v):
        """Ensure message type is recognized."""
        allowed_types = {'text', 'image', 'audio', 'video', 'document', 'location', 'contacts', 'button', 'interactive'}
        if v not in allowed_types:
            logger.warning(f"Unknown message type received: {v}")
        return v


class WhatsAppStatusUpdate(BaseModel):
    """
    Validates the structure of a WhatsApp status update (delivery receipt).
    """
    id: str = Field(..., description="WhatsApp Message ID (WAMID)")
    status: str = Field(..., description="Status: sent, delivered, read, failed")
    timestamp: str = Field(..., description="Unix timestamp as string")
    recipient_id: Optional[str] = None
    errors: Optional[List[Dict[str, Any]]] = Field(None, max_length=10)
    
    @validator('status')
    def validate_status(cls, v):
        """Ensure status is a recognized value."""
        allowed_statuses = {'sent', 'delivered', 'read', 'failed'}
        if v not in allowed_statuses:
            logger.warning(f"Unknown status received: {v}")
        return v


class WhatsAppValue(BaseModel):
    """
    The 'value' object within a webhook change notification.
    """
    messaging_product: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None
    contacts: Optional[List[Dict[str, Any]]] = Field(None, max_length=50)
    messages: Optional[List[WhatsAppMessage]] = Field(None, max_length=50)
    statuses: Optional[List[WhatsAppStatusUpdate]] = Field(None, max_length=50)


class WhatsAppChange(BaseModel):
    """
    A single change notification within an entry.
    """
    field: str
    value: WhatsAppValue


class WhatsAppEntry(BaseModel):
    """
    An entry in the webhook payload (Meta can batch multiple entries).
    """
    id: str
    changes: List[WhatsAppChange] = Field(..., max_length=10)


class WhatsAppWebhookPayload(BaseModel):
    """
    Root-level validation for the entire WhatsApp webhook payload.
    
    Security: This model enforces strict schema validation before any processing occurs.
    Invalid payloads are rejected early to prevent injection attacks.
    """
    object: str = Field(..., description="Should be 'whatsapp_business_account'")
    entry: List[WhatsAppEntry] = Field(..., max_length=10)
    
    @validator('object')
    def validate_object_type(cls, v):
        """Ensure this is a WhatsApp webhook."""
        if v != 'whatsapp_business_account':
            raise ValueError(f"Invalid object type: {v}. Expected 'whatsapp_business_account'")
        return v


# ============================================================================
# SECURITY FUNCTIONS
# ============================================================================

def verify_signature(body_bytes: bytes, signature_header: Optional[str]) -> bool:
    """
    Validates the X-Hub-Signature-256 header from Meta to ensure the request is authentic.
    Meta signs the request body using our App Secret (HMAC-SHA256).
    
    SECURITY IMPROVEMENTS:
    1. Uses hmac.compare_digest() to prevent timing attacks
    2. Handles malformed headers gracefully without crashing
    3. Validates header format before processing
    4. Constant-time comparison of signatures
    
    Args:
        body_bytes: Raw request body as bytes
        signature_header: Value of X-Hub-Signature-256 header
        
    Returns:
        bool: True if signature is valid, False otherwise
    """
    # Reject if no signature provided
    if not signature_header:
        logger.warning("⚠️ No signature header provided")
        return False
    
    # Reject if app secret is not configured
    if not settings.WHATSAPP_APP_SECRET:
        logger.error("CRITICAL: WHATSAPP_APP_SECRET is not set. Cannot verify webhooks.")
        return False
    
    # Parse header format: "sha256=<hex_signature>"
    # Handle malformed headers gracefully
    try:
        if "=" not in signature_header:
            logger.warning(f"⚠️ Malformed signature header: missing '=' delimiter")
            return False
        
        parts = signature_header.split("=", 1)
        if len(parts) != 2:
            logger.warning(f"⚠️ Malformed signature header: invalid format")
            return False
        
        algo, received_signature = parts
        
        # Validate algorithm
        if algo != "sha256":
            logger.warning(f"⚠️ Unsupported signature algorithm: {algo}")
            return False
        
        # Validate signature is hex string
        if not received_signature or not all(c in '0123456789abcdefABCDEF' for c in received_signature):
            logger.warning(f"⚠️ Invalid signature format: not a valid hex string")
            return False
        
    except Exception as e:
        logger.error(f"❌ Error parsing signature header: {e}")
        return False
    
    # Calculate expected signature
    try:
        mac = hmac.new(
            settings.WHATSAPP_APP_SECRET.encode('utf-8'), 
            msg=body_bytes, 
            digestmod=hashlib.sha256
        )
        expected_signature = mac.hexdigest()
        
        # SECURITY: Use constant-time comparison to prevent timing attacks
        # This prevents attackers from using response time to guess the signature
        is_valid = hmac.compare_digest(expected_signature, received_signature.lower())
        
        if not is_valid:
            logger.warning(f"⚠️ Signature mismatch - potential tampering detected")
        
        return is_valid
        
    except Exception as e:
        logger.error(f"❌ Error computing signature: {e}")
        return False


# ============================================================================
# WEBHOOK ENDPOINTS
# ============================================================================

@router.post("/webhooks/whatsapp")
async def whatsapp_webhook(
    request: Request,
    x_hub_signature_256: Optional[str] = Header(None, alias="X-Hub-Signature-256"),
    db: Session = Depends(get_db)
):
    """
    Main entry point for WhatsApp Cloud API Webhooks.
    
    SECURITY FEATURES:
    1. Timing-attack resistant signature verification
    2. Pydantic-based schema validation
    3. Text length sanitization (max 4096 chars)
    4. Graceful error handling with 200 OK to prevent Meta retries
    5. Comprehensive logging for security auditing
    """
    # ========================================================================
    # STEP 1: SIGNATURE VERIFICATION (Critical Security Check)
    # ========================================================================
    # We must read the raw bytes for HMAC verification
    raw_body = await request.body()
    
    if not verify_signature(raw_body, x_hub_signature_256):
        logger.warning(
            f"⚠️ SECURITY ALERT: Webhook signature verification failed. "
            f"IP: {client_ip_of(request)}"
        )
        raise HTTPException(status_code=401, detail="Invalid signature")
    
    # ========================================================================
    # STEP 2: JSON PARSING
    # ========================================================================
    try:
        payload_dict = json.loads(raw_body)
    except json.JSONDecodeError as e:
        logger.error(f"❌ Received invalid JSON in webhook: {e}")
        # Return 200 OK to prevent Meta from retrying invalid payloads
        return {"status": "error", "message": "Invalid JSON"}
    
    # ========================================================================
    # STEP 3: SCHEMA VALIDATION (Pydantic)
    # ========================================================================
    try:
        # Validate entire payload structure using Pydantic
        validated_payload = WhatsAppWebhookPayload(**payload_dict)
        logger.info(f"✅ Webhook payload validated successfully")
        
    except ValidationError as e:
        # Log validation errors for security auditing
        logger.error(
            f"❌ SECURITY: Invalid webhook payload schema. "
            f"Errors: {e.errors()}"
        )
        # Return 200 OK to prevent Meta from retrying invalid payloads indefinitely
        # This prevents DoS via repeated invalid payload submissions
        return {"status": "error", "message": "Invalid payload schema"}
    
    except Exception as e:
        logger.error(f"❌ Unexpected error during validation: {e}")
        return {"status": "error", "message": "Validation failed"}
    
    # ========================================================================
    # STEP 4: INITIALIZE SERVICES
    # ========================================================================
    chat_svc = ChatService(db)
    status_svc = StatusService(db)
    # ========================================================================
    # STEP 5: PROCESS VALIDATED ENTRIES
    # ========================================================================
    from app.models.tenant import Tenant

    for entry in validated_payload.entry:
        for change in entry.changes:
            val = change.value
            
            # --- BYON: Multi-Tenant Webhook Routing ---
            phone_number_id = val.metadata.get("phone_number_id") if val.metadata else None
            if not phone_number_id:
                logger.warning("No phone_number_id found in webhook metadata. Skipping.")
                continue
                
            # The phone number id is what names the workspace, so this lookup
            # cannot be tenant-scoped: on a plain session the policy matches no
            # rows, the route answers 404 and Meta retries then gives up, losing
            # every inbound message. Declared for the lookup, then the workspace
            # it found confines the rest of the entry, the way
            # _resolved_workspace does it for forwarded email.
            set_identity_lookup_mode(db)
            tenant = db.query(Tenant).filter(Tenant.wa_phone_number_id == phone_number_id).first()
            if not tenant:
                # A 200 here told the sender everything was fine while the
                # message went nowhere: silent data loss under a success code.
                # 404 is the truth, and Meta retries a non-2xx, which is what we
                # want until somebody links the number to a workspace.
                logger.warning(
                    f"Unlinked phone number ID {phone_number_id}. Refusing webhook with 404."
                )
                raise HTTPException(
                    status_code=404,
                    detail="No workspace is linked to this WhatsApp phone number id.",
                )
                
            webhook_tenant_id = tenant.id
            set_tenant_id(webhook_tenant_id)
            apply_tenant_context(db)
            
            # --- A. Handle Incoming Messages (User -> Bot) ---
            if val.messages:
                for msg in val.messages:
                    try:
                        # Process text messages
                        # Note: Text length is already validated by Pydantic (max 4096 chars)
                        if msg.type == "text" and msg.text:
                            sender = msg.from_
                            text_body = msg.text.body
                            wamid = msg.id
                            
                            # Additional sanitization check (defense in depth)
                            if len(text_body) > MAX_TEXT_LENGTH:
                                logger.warning(
                                    f"⚠️ SECURITY: Text body exceeds max length. "
                                    f"Truncating message {wamid}"
                                )
                                text_body = text_body[:MAX_TEXT_LENGTH]
                            
                            # One stranger can message this number as often as
                            # they like. Past the ceiling the message is not
                            # stored, no contact is created and nobody is
                            # notified: Meta still gets its 200, because a retry
                            # would only repeat the same refusal.
                            if not await inbound_limit.allow(webhook_tenant_id, sender):
                                continue

                            # Save to DB (ChatService handles Contact lookup logic)
                            stored = chat_svc.save_incoming(webhook_tenant_id, sender, text_body, message_id=wamid)
                            if stored is None:
                                # A redelivery of a message somebody deleted. Meta
                                # still gets its 200 - a retry would only repeat
                                # the same refusal - and nothing is stored.
                                continue
                            logger.info(f"📩 Saved message {wamid} from {sender}")

                            # Why we may hold this, and whether it is somebody
                            # asking to be left alone.
                            consent_svc = ConsentService(db)
                            consent_svc.record_inbound_enquiry(webhook_tenant_id, sender, stored)

                            if is_stop_message(text_body):
                                contact = consent_svc.find_contact(webhook_tenant_id, sender)
                                if contact is not None:
                                    consent_svc.revoke_everywhere(
                                        webhook_tenant_id,
                                        contact.id,
                                        note="the customer sent STOP on WhatsApp",
                                    )
                                    logger.info(f"🛑 Marketing consent revoked for contact {contact.id}")
                            db.commit()
                        
                        # A file: a photo, a voice note, a video or a document.
                        #
                        # The row is written now and the bytes are fetched in a
                        # worker, because the provider's download URL is dead in
                        # five minutes and its media id in seven days: whatever
                        # is not fetched on arrival is lost. The message itself is
                        # stored either way, so the thread shows that a file came
                        # even when the file could not be kept.
                        elif msg.type in {"image", "audio", "video", "document"}:
                            attachment = getattr(msg, msg.type, None)
                            if attachment is None or not attachment.id:
                                logger.warning(
                                    f"ℹ️ {msg.type} message {msg.id} arrived with no media id; "
                                    "nothing to fetch"
                                )
                                continue

                            # A stranger can send files as readily as text, so the
                            # same ceiling applies before anything is stored.
                            if not await inbound_limit.allow(webhook_tenant_id, msg.from_):
                                continue

                            stored = chat_svc.save_incoming(
                                webhook_tenant_id,
                                msg.from_,
                                (attachment.caption or "").strip(),
                                message_id=msg.id,
                                message_type=msg.type,
                            )
                            if stored is None:
                                # Deleted before, and a redelivery does not bring
                                # the message or its file back.
                                continue
                            logger.info(f"📎 Saved {msg.type} message {msg.id} from {msg.from_}")

                            # A file with a question attached is still an enquiry.
                            ConsentService(db).record_inbound_enquiry(
                                webhook_tenant_id, msg.from_, stored
                            )

                            media_row = inbound_media.record_arrival(
                                db,
                                webhook_tenant_id,
                                stored,
                                kind=msg.type,
                                provider_media_id=attachment.id,
                                mime_type=attachment.mime_type,
                                filename=attachment.filename,
                            )
                            db.commit()

                            # The queue is its own failure: a broker that is down
                            # must not turn a stored message into a 500, and the
                            # row already says the file is pending.
                            try:
                                fetch_inbound_media.delay(webhook_tenant_id, media_row.id)
                            except Exception as exc:
                                logger.error(
                                    f"⚠️ Could not queue the fetch for {msg.type} message "
                                    f"{msg.id} (media row {media_row.id}): {exc}"
                                )
                        
                    except Exception as e:
                        logger.error(
                            f"❌ Failed to process message {msg.id}: {e}",
                            exc_info=True
                        )
                        # Continue processing other messages
            
            # --- B. Handle Status Updates (Sent/Delivered/Read) ---
            if val.statuses:
                for status_update in val.statuses:
                    try:
                        wamid = status_update.id
                        status_state = status_update.status
                        
                        # Extract error info if delivery failed
                        error_data = None
                        if status_update.errors:
                            error_data = json.dumps(status_update.errors)
                        
                        # Update the BulkMessage or ChatMessage status
                        status_svc.update_status(webhook_tenant_id, wamid, status_state, error_data)
                        logger.debug(f"📊 Status update for {wamid}: {status_state}")
                        
                    except Exception as e:
                        logger.error(
                            f"❌ Failed to update status for {status_update.id}: {e}",
                            exc_info=True
                        )
                        # Continue processing other status updates
    
    # ========================================================================
    # STEP 6: ACKNOWLEDGE RECEIPT
    # ========================================================================
    # We must return 200 OK immediately, or Meta will retry sending the webhook.
    return {"status": "ok"}


@router.get("/webhooks/whatsapp")
def verify_webhook(
    request: Request,
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
    hub_challenge: str = Query(None, alias="hub.challenge")
):
    """
    Verification endpoint used by Meta when you first configure the webhook URL.
    
    SECURITY: Requires WHATSAPP_VERIFY_TOKEN to be configured in environment.
    No fallback is provided - the application will fail to start if missing.
    """
    # SECURITY FIX: No fallback allowed. Token must be explicitly configured.
    if not settings.WHATSAPP_VERIFY_TOKEN:
        logger.error("CRITICAL: WHATSAPP_VERIFY_TOKEN is not configured")
        raise HTTPException(status_code=500, detail="Server misconfiguration")
    
    VERIFY_TOKEN = settings.WHATSAPP_VERIFY_TOKEN
    
    # Use constant-time comparison for verify token as well
    if hub_mode == "subscribe" and hub_verify_token and hmac.compare_digest(hub_verify_token, VERIFY_TOKEN):
        logger.info("✅ Webhook verified successfully.")
        # Meta compares the echoed challenge byte for byte, so it goes back as the
        # exact string it sent. Casting it to an int would drop leading zeros and
        # fail the handshake.
        return PlainTextResponse(hub_challenge)
    
    logger.warning("⚠️ Webhook verification failed.")
    raise HTTPException(status_code=403, detail="Verification failed")
