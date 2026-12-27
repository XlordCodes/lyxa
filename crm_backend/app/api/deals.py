# app/api/deals.py
"""
Module: Deals API Router
Context: Pod B - Inference Layer.

Exposes REST endpoints for Deals read operations.
Uses DealService for proper layering.
"""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status, Header
from sqlalchemy.orm import Session

from app.core.errors import Refusal
from app.database import get_db
from app.models.auth import User
from app.core.permissions import require_member, require_viewer
from app.core.reauth import CONFIRM_HEADER, require_password
from app.schemas.crm import (
    DealAttachmentIn,
    DealAttachmentOut,
    DealClose,
    DealCreate,
    DealNoteIn,
    DealNoteOut,
    DealOut,
    DealReopen,
    DealUpdate,
)
from app.api.pagination import set_total, set_total_value
from app.services import deal_notes_service, file_store
from app.services.deal_service import DealService

router = APIRouter()
logger = logging.getLogger(__name__)

def get_service(db: Session = Depends(get_db)) -> DealService:
    """The deal service, built on this request's session."""
    return DealService(db)

@router.get("/", response_model=List[DealOut], status_code=status.HTTP_200_OK)
def list_deals(
    response: Response,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    q: str | None = Query(None, description="Search the deal's lead: name, email or phone"),
    lead_id: int | None = Query(None, ge=1, description="Only the deals of this lead"),
    contact_id: int | None = Query(None, ge=1, description="Only the deals of this contact"),
    service: DealService = Depends(get_service),
    current_user: User = Depends(require_viewer())
):
    """
    Get a paginated list of deals for the authenticated user's tenant.

    lead_id and contact_id narrow the list inside the workspace. An id from
    another workspace is not an error and not a leak: it matches nothing,
    because the tenant filter is applied either way.
    """
    set_total(
        response,
        service.count_deals(
            tenant_id=current_user.tenant_id, q=q, lead_id=lead_id, contact_id=contact_id
        ),
    )
    # The value of everything these filters match, not of the page below. The
    # board shows a total for a pipeline it only partly loads, and a total it
    # worked out from the rows it happened to fetch is a smaller number than the
    # truth with nothing on screen saying so.
    set_total_value(
        response,
        service.total_value(
            tenant_id=current_user.tenant_id, q=q, lead_id=lead_id, contact_id=contact_id
        ),
    )
    return service.list_deals(
        tenant_id=current_user.tenant_id,
        limit=limit,
        skip=skip,
        q=q,
        lead_id=lead_id,
        contact_id=contact_id,
    )


@router.post("/", response_model=DealOut, status_code=status.HTTP_201_CREATED)
def create_deal(
    payload: DealCreate,
    service: DealService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Opens a deal by hand.

    A lead outside this workspace is a 400 that names it, not a 500 from the
    foreign key: the workspace is asked first.
    """
    try:
        return service.create_deal(
            tenant_id=current_user.tenant_id,
            schema=payload,
            seller_id=current_user.id,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.patch("/{deal_id}", response_model=DealOut)
def update_deal(
    deal_id: int,
    payload: DealUpdate,
    service: DealService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Changes a deal's value, stage or seller. Omitted fields are left alone.

    A stage outside the fixed set is refused by the schema with the list of
    what is allowed; a deal in another workspace is a 404.
    """
    try:
        deal = service.update_deal(
            current_user.tenant_id, deal_id, payload, actor_id=current_user.id
        )
    except Refusal as refused:
        # A closed deal is finished: the sentence says so and names the action
        # that would reopen it, rather than accepting a change nobody meant.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(refused))
    if deal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deal not found")
    return deal


@router.post("/{deal_id}/close", response_model=DealOut)
def close_deal(
    deal_id: int,
    payload: DealClose,
    service: DealService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    End a deal as an action of its own, and write down what it closed at.

    The board may still ask for this with a drag, but the request names the
    action and the trail records a close rather than a field that moved.
    """
    try:
        deal = service.close_deal(
            current_user.tenant_id,
            deal_id,
            actor_id=current_user.id,
            outcome=payload.outcome,
            lost_reason=payload.lost_reason,
        )
    except Refusal as refused:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(refused))
    if deal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deal not found")
    return deal


@router.post("/{deal_id}/reopen", response_model=DealOut)
def reopen_deal(
    deal_id: int,
    payload: DealReopen,
    service: DealService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Put a won or lost deal back in the pipeline, as an action of its own.

    Closing a deal ends it. Reopening is the deliberate way back, and it is
    written to the deal's own trail with the stage it came from.
    """
    try:
        deal = service.reopen(
            current_user.tenant_id,
            deal_id,
            actor_id=current_user.id,
            stage_id=payload.stage_id,
            stage_name=payload.stage,
        )
    except Refusal as refused:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(refused))
    if deal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deal not found")
    return deal


@router.delete("/{deal_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_deal(
    deal_id: int,
    confirm_password: Optional[str] = Header(None, alias=CONFIRM_HEADER),
    service: DealService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Deletes a deal. A second delete of the same id is a 404 that says so, which
    is the honest answer: there is nothing there to delete.

    A deal is not recoverable once deleted, so the caller proves it is them.
    """
    require_password(current_user, confirm_password)
    if not service.delete_deal(current_user.tenant_id, deal_id, current_user.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deal not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- what was said about this deal, and what came with it -------------------
#
# Both panels are the deal's own: a note is written on the deal and on the
# customer behind it (whose customer comes from deal_identity, never from reading
# lead_id here), and a file is one the workspace already stored through POST
# /files. Neither route invents a second way to write either thing.


@router.post("/{deal_id}/notes", response_model=DealNoteOut, status_code=status.HTTP_201_CREATED)
def add_deal_note(
    deal_id: int,
    payload: DealNoteIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Write one note about this deal.

    A viewer reads notes and does not write them, which is the same rule as the
    rest of the deal: reading a pipeline is not editing one.
    """
    try:
        row = deal_notes_service.add_note(
            db,
            current_user.tenant_id,
            deal_id,
            payload.body,
            author_id=current_user.id,
        )
    except Refusal as refused:
        raise HTTPException(status_code=refused.status_code, detail=str(refused))
    return row


@router.get("/{deal_id}/notes", response_model=List[DealNoteOut])
def list_deal_notes(
    deal_id: int,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """What was written about this deal, most recent first."""
    try:
        return deal_notes_service.list_notes(db, current_user.tenant_id, deal_id, limit=limit)
    except Refusal as refused:
        raise HTTPException(status_code=refused.status_code, detail=str(refused))


@router.post(
    "/{deal_id}/attachments", response_model=DealAttachmentOut, status_code=status.HTTP_201_CREATED
)
def attach_deal_file(
    deal_id: int,
    payload: DealAttachmentIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Put a file the workspace already stored onto this deal.

    Uploading is POST /files, where the type is taken from the first bytes and
    the size is capped. This links the result; the same file attached twice to
    the same deal is one link, not two.
    """
    try:
        link, stored = deal_notes_service.attach_file(
            db, current_user.tenant_id, deal_id, payload.file_id, uploaded_by=current_user.id
        )
    except Refusal as refused:
        raise HTTPException(status_code=refused.status_code, detail=str(refused))
    return DealAttachmentOut(
        file_id=stored.id,
        filename=stored.filename,
        mime_type=stored.mime_type,
        byte_size=stored.byte_size,
        created_at=link.created_at,
    )


@router.get("/{deal_id}/attachments", response_model=List[DealAttachmentOut])
def list_deal_files(
    deal_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """The files on this deal, newest first."""
    try:
        rows = deal_notes_service.list_attachments(db, current_user.tenant_id, deal_id)
    except Refusal as refused:
        raise HTTPException(status_code=refused.status_code, detail=str(refused))
    return [
        DealAttachmentOut(
            file_id=stored.id,
            filename=stored.filename,
            mime_type=stored.mime_type,
            byte_size=stored.byte_size,
            created_at=link.created_at,
        )
        for link, stored in rows
    ]


@router.get("/{deal_id}/attachments/{file_id}")
def download_deal_file(
    deal_id: int,
    file_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    Serve one file that is on this deal.

    Scoped to the workspace AND the deal: a file that exists in the workspace but
    hangs off another deal is not this deal's to hand out. The response headers
    are the same as every other stored file in this product - an attachment,
    opaque bytes, nosniff, sandboxed, never rendered in the app's own origin.
    """
    try:
        row, content = deal_notes_service.download(
            db, current_user.tenant_id, deal_id, file_id
        )
    except Refusal as refused:
        raise HTTPException(status_code=refused.status_code, detail=str(refused))

    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": file_store.content_disposition(row.filename),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/{deal_id}/attachments/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def detach_deal_file(
    deal_id: int,
    file_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Take a file off this deal. The file itself stays in the store."""
    try:
        deal_notes_service.detach(db, current_user.tenant_id, deal_id, file_id)
    except Refusal as refused:
        raise HTTPException(status_code=refused.status_code, detail=str(refused))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
