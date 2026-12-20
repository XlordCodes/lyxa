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
from app.schemas.crm import DealClose, DealCreate, DealOut, DealReopen, DealUpdate
from app.api.pagination import set_total, set_total_value
from app.services.deal_service import DealService

router = APIRouter()
logger = logging.getLogger(__name__)

def get_service(db: Session = Depends(get_db)) -> DealService:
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
            current_user.tenant_id, deal_id, actor_id=current_user.id, stage=payload.stage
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
