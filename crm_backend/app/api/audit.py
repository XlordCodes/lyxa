# app/api/audit.py
"""
Module: Audit API
Context: Pod B - Module 3 (Interface Layer)

Exposes read-only endpoints for:
1. System Audit Logs (Compliance/Debugging)
2. User Activity Feeds (Dashboard Timeline)

All queries routed through AuditService for proper layering.
"""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.permissions import require_viewer
from app.models.auth import User

from app.services.audit_service import AuditService
from app.schemas.audit import AuditLogOut, ActivityFeedOut

router = APIRouter()

def get_audit_service(db: Session = Depends(get_db)) -> AuditService:
    return AuditService(db)

@router.get("/logs", response_model=List[AuditLogOut])
def list_audit_logs(
    entity: Optional[str] = Query(None, description="Filter by entity type (e.g., 'Lead')"),
    user_id: Optional[int] = Query(None, description="Filter by Actor ID"),
    limit: int = Query(50, ge=1, le=1000),
    skip: int = Query(0, ge=0),
    service: AuditService = Depends(get_audit_service),
    current_user: User = Depends(require_viewer())
):
    """
    Get system-wide audit logs for the tenant.
    Routed through AuditService for proper layering.
    """
    if not current_user.tenant_id:
        return []

    return service.list_logs(
        tenant_id=current_user.tenant_id,
        entity=entity,
        limit=limit, 
        skip=skip
    )

@router.get("/activity", response_model=List[ActivityFeedOut])
def get_my_activity(
    limit: int = Query(20, ge=1, le=100),
    service: AuditService = Depends(get_audit_service),
    current_user: User = Depends(require_viewer())
):
    """
    Get the smart activity feed for the current user's tenant.

    Phase 12: Returns ALL events for the logged-in user, plus only high-signal
    events (create, convert) for other team members within the same tenant.
    """
    if not current_user.tenant_id:
        return []

    return service.get_smart_feed(
        tenant_id=current_user.tenant_id,
        current_user_id=current_user.id,
        limit=limit,
    )
