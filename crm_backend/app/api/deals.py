# app/api/deals.py
"""
Module: Deals API Router
Context: Pod B - Inference Layer.

Exposes REST endpoints for Deals read operations.
Uses DealService for proper layering.
"""

import logging
from typing import List
from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import User
from app.core.permissions import require_viewer
from app.schemas.crm import DealOut
from app.api.pagination import set_total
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
    service: DealService = Depends(get_service),
    current_user: User = Depends(require_viewer())
):
    """
    Get a paginated list of deals for the authenticated user's tenant.
    """
    if not current_user.tenant_id:
        return []

    set_total(response, service.count_deals(tenant_id=current_user.tenant_id, q=q))
    return service.list_deals(
        tenant_id=current_user.tenant_id,
        limit=limit,
        skip=skip,
        q=q,
    )
