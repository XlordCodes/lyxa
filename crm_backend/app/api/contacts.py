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
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.cache import invalidate_cache
from app.core.errors import Refusal
from app.database import get_db
from app.models.auth import User
from app.core.permissions import require_member, require_viewer 
from app.core.reauth import CONFIRM_HEADER, require_password
from app.api.pagination import set_total
from app.services import contact_bulk, record_merge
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
    tag_id: int | None = Query(None, description="Only contacts carrying this label"),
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
    set_total(
        response,
        await service.count_contacts(tenant_id=current_user.tenant_id, q=q, tag_id=tag_id),
    )
    return await service.list_contacts(
        tenant_id=current_user.tenant_id,
        skip=skip,
        limit=limit,
        q=q,
        sort=sort,
        order=order,
        tag_id=tag_id,
    )

class DuplicateSideOut(BaseModel):
    """One side of a pair: enough to recognise the record without opening it."""

    id: int
    name: str
    phone: Optional[str] = None
    email: Optional[str] = None
    domain: Optional[str] = None


class DuplicatePairOut(BaseModel):
    """Two records that may be one, and why."""

    keep: DuplicateSideOut
    other: DuplicateSideOut
    reasons: List[str]


class MergeOut(BaseModel):
    """What a merge did: which record survived, and what moved onto it."""

    kept: int
    merged: int
    moved: dict


class ContactSelectionIn(BaseModel):
    """The customers a bulk action applies to."""

    contact_ids: List[int] = Field(default_factory=list)


class BulkAssignIn(ContactSelectionIn):
    owner_id: int


class BulkTagIn(ContactSelectionIn):
    tag_id: Optional[int] = None
    name: Optional[str] = None


class BulkOut(BaseModel):
    """What a bulk action did, in the numbers the person sees."""

    affected: int


def _bulk_refusal(exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=getattr(exc, "status_code", status.HTTP_400_BAD_REQUEST), detail=str(exc)
    )


@router.post("/contacts/bulk-assign", response_model=BulkOut)
def bulk_assign_contacts(
    payload: BulkAssignIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Hand a selection of customers to one person.

    A selection is all or nothing: an id that is not a live contact here answers
    the same 404 a made-up one does, and nothing is assigned.
    """
    try:
        moved = contact_bulk.assign(
            db, current_user.tenant_id, payload.contact_ids, payload.owner_id, current_user.id
        )
    except contact_bulk.BulkRefused as refused:
        raise _bulk_refusal(refused)
    return BulkOut(affected=moved)


@router.post("/contacts/bulk-tag", response_model=BulkOut)
def bulk_tag_contacts(
    payload: BulkTagIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Put one label on a selection of customers, creating it once if it is new."""
    try:
        labelled = contact_bulk.tag(
            db,
            current_user.tenant_id,
            payload.contact_ids,
            name=payload.name,
            tag_id=payload.tag_id,
            actor_id=current_user.id,
        )
    except contact_bulk.BulkRefused as refused:
        raise _bulk_refusal(refused)
    return BulkOut(affected=labelled)


@router.post("/contacts/bulk-delete", response_model=BulkOut)
def bulk_delete_contacts(
    payload: ContactSelectionIn,
    confirm_password: Optional[str] = Header(None, alias=CONFIRM_HEADER),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Delete a selection of customers, or none of them.

    One request can remove a whole list, which is exactly the shape a stolen
    session would use, so the caller proves it is them first. A customer with deals
    or a live invoice schedule stops the whole selection, and the refusal names
    them.
    """
    require_password(current_user, confirm_password)
    try:
        deleted = contact_bulk.delete(
            db, current_user.tenant_id, payload.contact_ids, current_user.id
        )
    except contact_bulk.BulkRefused as refused:
        raise _bulk_refusal(refused)
    return BulkOut(affected=deleted)


@router.get("/contacts/duplicates", response_model=List[DuplicatePairOut])
def list_duplicate_contacts(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    Pairs of contacts in this workspace that may be the same person, and why.

    A pair is on the list because the two records share a phone number, an email
    address or a name. The reason travels with the pair: "these two look alike" is
    not something a person can act on, and a list that does not say why is a list
    somebody has to check by hand.
    """
    return record_merge.candidates(db, current_user.tenant_id, limit=limit)


class MergeIn(BaseModel):
    """Which record survives, and which is folded into it."""

    model_config = ConfigDict(extra="forbid")

    keep_id: int = Field(..., ge=1)
    merge_id: int = Field(..., ge=1)


@router.post("/contacts/merge", response_model=MergeOut)
async def merge_two_contacts(
    payload: MergeIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Fold one contact into another, moving everything that pointed at it.

    The loser keeps its row and stops being a live record: the invoices, the
    thread and the trail still name it, and a merge that removed the row would
    make its own trail unreadable. The response says what moved, so a person can
    see the merge did what it claimed.
    """
    try:
        result = record_merge.merge(
            db,
            current_user.tenant_id,
            winner_id=payload.keep_id,
            loser_id=payload.merge_id,
            actor_id=current_user.id,
        )
    except Refusal as refused:
        db.rollback()
        raise HTTPException(status_code=refused.status_code, detail=str(refused))
    # The list is cached for a minute, and a merge changes it. Without this the
    # screen keeps showing the record that was just folded away for a minute after
    # somebody merged it, which reads as the merge not having happened.
    await invalidate_cache(f"contacts:{current_user.tenant_id}:*")
    return result


@router.get("/contacts/{contact_id}", response_model=ContactOut)
async def get_contact(
    contact_id: int,
    response: Response,
    current_user: User = Depends(require_viewer()),
    service: ContactService = Depends(get_service),
    db: Session = Depends(get_db),
):
    """
    Get a specific contact by ID.

    A link somebody saved months ago can name a row that has since been merged into
    another one. It lands on the person who exists, not on a tombstone: the survivor
    is returned, and the response says which id was asked for so the screen can say
    "merged into this record" rather than quietly showing a different person.
    """
    row, asked, was_merged = record_merge.resolve_live(db, current_user.tenant_id, contact_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
    if was_merged:
        # In the body rather than a header: the screen has to render it, and a
        # header a client forgets to read is a silent lie about which person is on
        # screen.
        response.headers["X-Merged-From"] = str(asked)
        body = ContactOut.model_validate(row).model_dump()
        body["merged_from_id"] = asked
        return body
    return row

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

    A contact that was merged into another one is refused: a write landing on a
    record the client did not name is a surprise that changes somebody else's data,
    and the refusal carries the survivor's id so the client can retry deliberately.
    """
    try:
        record_merge.refuse_write_to_merged(
            service.db, current_user.tenant_id, contact_id
        )
        return await service.update_contact(
            contact_id, current_user.tenant_id, contact_update, actor_id=current_user.id
        )
    except Refusal as refused:
        # A Refusal carries its own status, and it is more specific than the
        # ValueError branch below: "this record was merged into that one" is a
        # conflict, not a bad request, and a client branches on the difference.
        raise HTTPException(status_code=refused.status_code, detail=str(refused))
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
    record_merge.refuse_write_to_merged(service.db, current_user.tenant_id, contact_id)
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
