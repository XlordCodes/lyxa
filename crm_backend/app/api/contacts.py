# app/api/contacts.py
"""
Module: Contacts API Router
Context: Pod A - Interface Layer.

Exposes REST endpoints for managing Contacts.
Delegates all business logic, validation, and caching to ContactService.
"""

from typing import List, Literal, Optional

import logging

from fastapi import APIRouter, HTTPException, Depends, Query, Response, status, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import User
from app.core.permissions import require_member, require_viewer 
from app.core.reauth import CONFIRM_HEADER, require_password
from app.api.pagination import set_total
from app.services.contact_service import ContactService
from app.schemas.crm import ContactCreate, ContactUpdate, ContactOut
from app.models.crm import Contact
from app.services.audit_service import AuditService
from app.services.consent_service import BASIS_EXPLICIT, ConsentService

logger = logging.getLogger(__name__)

router = APIRouter()

# --- Dependency Injection ---

def get_service(db: Session = Depends(get_db)) -> ContactService:
    """
    Factory to create the ContactService with the current DB session.
    """
    return ContactService(db)

# --- Endpoints ---

@router.post("/contacts", response_model=ContactOut, status_code=status.HTTP_201_CREATED)
async def create_contact(
    contact: ContactCreate, 
    current_user: User = Depends(require_member()),
    service: ContactService = Depends(get_service)
):
    """
    Create a new contact in the caller's workspace.

    The caller becomes the contact's owner (an assignment, not a permission),
    and the workspace's cached contact list is invalidated.
    """
    try:
        return await service.create_contact(
            tenant_id=current_user.tenant_id,
            owner_id=current_user.id,
            data=contact
        )
    except ValueError as e:
        # Catch duplicate email/phone errors from service
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception:
        # A bare 500 with the exception dropped leaves nothing to work from:
        # the caller sees "Internal Server Error" and so does the log. The
        # message stays generic to the caller and the cause goes to the log.
        logger.exception(
            "contact create failed",
            extra={"tenant_id": current_user.tenant_id, "user_id": current_user.id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal Server Error",
        )

@router.get("/contacts", response_model=List[ContactOut])
async def get_contacts(
    response: Response,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    q: str | None = Query(None, description="Search name, email, phone or company"),
    sort: str = Query("created_at", description="name, email, phone or created_at"),
    order: str = Query("desc", description="asc or desc"),
    current_user: User = Depends(require_viewer()),
    service: ContactService = Depends(get_service)
):
    """
    Get the workspace's contacts.

    Workspace-wide: every role reads every contact in the workspace. The
    contact's owner_id records who it is assigned to, not who may see it.
    Uses Read-Through Caching (Redis), keyed per workspace.
    """
    # The sort is a workspace question, not a page question. Sorting the rows
    # already loaded answers "the first 25 names, in order", which reads as
    # "the first 25 contacts by name" and is a different list.
    set_total(response, await service.count_contacts(tenant_id=current_user.tenant_id, q=q))
    return await service.list_contacts(
        tenant_id=current_user.tenant_id,
        skip=skip,
        limit=limit,
        q=q,
        sort=sort,
        order=order,
    )

@router.get("/contacts/{contact_id}", response_model=ContactOut)
async def get_contact(
    contact_id: int, 
    current_user: User = Depends(require_viewer()),
    service: ContactService = Depends(get_service)
):
    """
    Get a specific contact by ID.
    """
    try:
        return await service.get_contact(contact_id, current_user.tenant_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")

@router.put("/contacts/{contact_id}", response_model=ContactOut)
async def update_contact(
    contact_id: int,
    contact_update: ContactUpdate,
    current_user: User = Depends(require_member()),
    service: ContactService = Depends(get_service)
):
    """
    Update a contact in the caller's workspace.

    Any member may update any contact in the workspace; the cached list is
    cleared for the whole workspace.
    """
    try:
        return await service.update_contact(
            contact_id, current_user.tenant_id, contact_update, actor_id=current_user.id
        )
    except ValueError as e:
        # Check if error message implies 'Not Found' or 'Conflict'
        if "not found" in str(e).lower():
             raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

@router.delete("/contacts/{contact_id}")
async def delete_contact(
    contact_id: int,
    confirm_password: Optional[str] = Header(None, alias=CONFIRM_HEADER),
    current_user: User = Depends(require_member()),
    service: ContactService = Depends(get_service)
):
    """
    Delete a contact.

    Deleting a customer is not undoable, so the caller proves it is them first:
    a session token alone is not enough to remove a record.
    """
    require_password(current_user, confirm_password)
    try:
        await service.delete_contact(
            contact_id, current_user.tenant_id, actor_id=current_user.id
        )
        return {"status": "deleted"}
    except ValueError as e:
        message = str(e)
        if "not found" in message.lower():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
        # Something real is in the way (invoices in the customer's name), and
        # the person can act on the message, so it is a 409 and not a 500.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)

# --- Consent ---------------------------------------------------------------

class ConsentIn(BaseModel):
    """A grant or a revocation, recorded as an event."""

    channel: Literal["whatsapp", "email", "sms"]
    purpose: Literal["enquiry", "service", "marketing"]
    action: Literal["granted", "revoked"]
    # Required for a marketing grant: where the yes came from. One of the five
    # the screen offers, so recording a yes is one click and a date.
    source: Optional[Literal["inbound", "website", "in_person", "import", "other"]] = None
    # Kept for rows that recorded the words shown. Not required, not asked for.
    wording: Optional[str] = Field(None, max_length=2000)
    note: Optional[str] = Field(None, max_length=500)


@router.get("/contacts/{contact_id}/consent")
def read_consent(
    contact_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
    service: ContactService = Depends(get_service),
):
    """
    Every purpose on every channel for one customer, with what backs it.

    The current state comes from the newest consent event; the history behind it
    is what a tenant shows when somebody asks what they agreed to.
    """
    exists = (
        db.query(Contact.id)
        .filter(Contact.id == contact_id, Contact.tenant_id == current_user.tenant_id)
        .first()
    )
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
    return ConsentService(db).summary(current_user.tenant_id, contact_id)


@router.post("/contacts/{contact_id}/consent", status_code=status.HTTP_201_CREATED)
def record_consent(
    contact_id: int,
    payload: ConsentIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Record a grant or a revocation for one customer, channel and purpose.

    A marketing grant without a source is refused: a yes with nothing saying
    where it came from is not evidence of anything.
    """
    exists = (
        db.query(Contact.id)
        .filter(Contact.id == contact_id, Contact.tenant_id == current_user.tenant_id)
        .first()
    )
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")

    service = ConsentService(db)
    try:
        event = service.record(
            current_user.tenant_id,
            contact_id,
            payload.channel,
            payload.purpose,
            payload.action,
            basis=BASIS_EXPLICIT if payload.action == "granted" else None,
            source=payload.source,
            wording=payload.wording,
            actor_id=current_user.id,
            note=payload.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    AuditService(db).log_event(
        actor_id=current_user.id,
        entity="Contact",
        entity_id=contact_id,
        action=f"consent_{payload.action}",
        changes={},
        meta={
            "channel": payload.channel,
            "purpose": payload.purpose,
            "source": payload.source,
            "wording": payload.wording,
        },
        tenant_id=current_user.tenant_id,
    )

    return {
        "id": event.id,
        "channel": event.channel,
        "purpose": event.purpose,
        "action": event.action,
        "basis": event.basis,
        "source": event.source,
        "wording": event.wording,
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }
