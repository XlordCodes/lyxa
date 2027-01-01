# app/api/leads.py
"""
Module: Leads API Router
Context: Pod B - Interface Layer (Module 1).

Exposes REST endpoints for managing Leads and promoting them to Deals.
Delegates all business logic to LeadService.

SECURITY CONTROLS:
- Duplicate email detection on create
- Owner validation on create
- State lock on converted leads (cannot edit)
"""

import logging
from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status, Header
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

# --- Core Imports ---
from app.database import get_db
from app.core.errors import internal_error
from app.core.reauth import CONFIRM_HEADER, require_password
from app.core.permissions import require_member, require_viewer
from app.models.auth import User

# --- Domain Imports ---
from app.api.pagination import set_total
from app.services.lead_service import LeadService
from app.services.audit_service import AuditService
from app.schemas.crm import LeadCreate, LeadUpdate, LeadOut, DealOut, BulkLeadDelete, BulkLeadUpdate, BulkLeadCreate
from app.schemas.audit import AuditLogOut

# Initialize Router
router = APIRouter()
logger = logging.getLogger(__name__)

# --- Dependency Injection ---

def get_service(db: Session = Depends(get_db)) -> LeadService:
    """
    Factory function to instantiate the LeadService.
    
    CRITICAL FIX: We pass only the 'db' session. 
    The Service handles initializing its own Repositories internally.
    """
    return LeadService(db)

def get_audit_service(db: Session = Depends(get_db)) -> AuditService:
    """Factory function to instantiate AuditService for timeline queries."""
    return AuditService(db)

# --- Endpoints ---

@router.post("/", response_model=LeadOut, status_code=status.HTTP_201_CREATED)
def create_lead(
    lead_in: LeadCreate,
    service: LeadService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Create a new Lead.
    
    - Enforces tenant isolation (Lead belongs to User's Tenant).
    - Sets the current user as the Lead owner.
    """
    return service.create_lead(
        tenant_id=current_user.tenant_id, 
        owner_id=current_user.id, 
        data=lead_in
    )

@router.get("/", response_model=List[LeadOut])
def list_leads(
    response: Response,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    statuses: Optional[List[str]] = Query(default=None, alias="statuses"),
    owner_id: Optional[int] = Query(default=None),
    created_after: Optional[datetime] = Query(default=None),
    q: Optional[str] = Query(default=None, description="Search name, email or phone"),
    unowned: bool = Query(
        default=False,
        description="Only leads nobody owns - what a form leaves with auto-assign off",
    ),
    service: LeadService = Depends(get_service),
    current_user: User = Depends(require_viewer())
):
    """
    Get a paginated list of leads for the current tenant.
    """
    # Sanitize empty list to None so repo skips the filter
    safe_statuses = statuses if statuses else None

    set_total(
        response,
        service.count_leads(
            tenant_id=current_user.tenant_id,
            statuses=safe_statuses,
            owner_id=owner_id,
            created_after=created_after,
            q=q,
            unowned=unowned,
        ),
    )
    return service.list_leads(
        tenant_id=current_user.tenant_id, 
        limit=limit, 
        skip=skip,
        statuses=safe_statuses,
        owner_id=owner_id,
        created_after=created_after,
        q=q,
        unowned=unowned,
    )

@router.post("/bulk-import", status_code=status.HTTP_201_CREATED)
def bulk_import_leads(
    payload: BulkLeadCreate,
    service: LeadService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Import a batch of pre-mapped leads into the system.
    """
    try:
        counts = service.bulk_create_leads(
            tenant_id=current_user.tenant_id,
            owner_id=current_user.id,
            leads_data=payload.leads,
            consent_basis=payload.consent_basis,
            source_file=payload.source_file,
        )
    except SQLAlchemyError as exc:
        # One transaction, one commit: a failure here applied nothing, and the
        # caller is told exactly that instead of being left to guess whether a
        # half-imported batch is sitting in the workspace.
        #
        # The person who sent it also gets a durable record, on its own session:
        # the import has already rolled back, and a notification that cannot be
        # written must not change that answer.
        from app.services import notifications

        # The service holds the session this request used; the import has
        # already rolled back, and notify catches its own failures.
        notifications.bulk_import_failed(
            service.db,
            tenant_id=current_user.tenant_id,
            user_id=current_user.id,
            received=len(payload.leads),
        )
        raise internal_error(
            "bulk lead import failed",
            exc,
            message="The import failed and nothing was applied.",
        )
    # The counts say what happened: rows inserted, rows already here, rows sent.
    return {
        "status": "success",
        "imported_count": counts["created"],
        "duplicates_skipped": counts["duplicates"],
        "received": counts["received"],
    }

@router.post("/bulk-delete", status_code=status.HTTP_200_OK)
def bulk_delete_leads(
    payload: BulkLeadDelete,
    confirm_password: Optional[str] = Header(None, alias=CONFIRM_HEADER),
    service: LeadService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Delete multiple leads at once.

    One request can remove a whole list, which is exactly the shape a stolen
    session would use, so the caller proves it is them first.
    """
    require_password(current_user, confirm_password)
    try:
        deleted_count = service.bulk_delete_leads(current_user.tenant_id, payload.lead_ids)
    except SQLAlchemyError as exc:
        raise internal_error(
            "bulk lead delete failed",
            exc,
            message="The delete failed and nothing was applied.",
        )
    return {"status": "success", "deleted_count": deleted_count}

@router.patch("/bulk-update", response_model=List[LeadOut])
def bulk_update_leads(
    payload: BulkLeadUpdate,
    service: LeadService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Update multiple leads at once.
    """
    # payload.updates is a plain Dict[str, Any] — pass it directly
    try:
        return service.bulk_update_leads(
            tenant_id=current_user.tenant_id,
            lead_ids=payload.lead_ids,
            updates=payload.updates
        )
    except SQLAlchemyError as exc:
        raise internal_error(
            "bulk lead update failed",
            exc,
            message="The update failed and nothing was applied.",
        )

@router.patch("/{lead_id}", response_model=LeadOut)
def update_lead(
    lead_id: int,
    lead_in: LeadUpdate,
    confirm_password: Optional[str] = Header(None, alias=CONFIRM_HEADER),
    service: LeadService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Update a Lead's details (name, email).

    Handing a lead to somebody else is a change of who owns the customer, so the
    caller proves it is them first - the same proof deleting one needs. Editing
    a name does not ask, because a name is easy to put back and an owner is not:
    the trail that follows the customer changes hands with it.
    
    SECURITY: Converted leads cannot be modified.
    
    Returns:
        Updated lead object
        
    Raises:
        400: If lead is converted (immutable)
        404: If lead not found
    """
    updates = lead_in.model_dump(exclude_unset=True)
    if updates.get("owner_id") is not None:
        require_password(current_user, confirm_password)

    try:
        return service.update_lead(
            tenant_id=current_user.tenant_id,
            lead_id=lead_id,
            updates=updates
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error updating lead {lead_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update lead."
        )

@router.get("/{lead_id}", response_model=LeadOut)
def get_lead(
    lead_id: int,
    service: LeadService = Depends(get_service),
    current_user: User = Depends(require_viewer())
):
    """
    Get one lead.

    Any role may read it; the lead has to belong to the caller's workspace.
    """
    return service.get_lead(tenant_id=current_user.tenant_id, lead_id=lead_id)


@router.put("/{lead_id}", response_model=LeadOut)
def replace_lead(
    lead_id: int,
    lead_in: LeadUpdate,
    service: LeadService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Update a lead.

    PUT is the same partial update as PATCH: callers that reach for PUT to fix a
    lead's phone number should not get a 405. Only the fields present in the
    body are changed.
    """
    return update_lead(
        lead_id=lead_id,
        lead_in=lead_in,
        service=service,
        current_user=current_user,
    )


@router.post("/{lead_id}/convert", response_model=DealOut)
def convert_lead_to_deal(
    lead_id: int,
    # 64-bit on purpose: deals.value_cents is a bigint now, and a value above
    # the column's range used to answer 500 with NumericValueOutOfRange. Out of
    # range is the caller's mistake, so it is a 422 that says so.
    value_cents: int = Query(
        ...,
        description="Estimated value of the deal in cents",
        ge=0,
        le=9_223_372_036_854_775_807,
    ),
    service: LeadService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Promote a Lead to a Deal.
    
    - Atomic Operation: Updates Lead status -> Creates Deal -> Fires Event.
    - Idempotent: Will fail if Lead is already converted.
    """
    try:
        return service.promote_to_deal(
            tenant_id=current_user.tenant_id,
            lead_id=lead_id,
            value_cents=value_cents,
            seller_id=current_user.id
        )
    except ValueError as e:
        # Catch business rule violations (e.g. "Lead already converted")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except HTTPException:
        # The service answers 404 for a lead in another workspace; without this
        # the catch-all below turned that into a 500 and hid the tenancy answer.
        raise
    except Exception as e:
        # Catch unexpected server errors
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, 
            detail="Failed to promote lead."
        )

@router.get("/{lead_id}/timeline", response_model=List[AuditLogOut])
def get_lead_timeline(
    lead_id: int,
    limit: int = Query(50, ge=1, le=200),
    audit_service: AuditService = Depends(get_audit_service),
    service: LeadService = Depends(get_service),
    current_user: User = Depends(require_viewer()),
):
    """
    Get the audit log timeline for a specific Lead.

    Phase 11: Returns chronological history of all actions (create, update, convert)
    performed on this lead, scoped by tenant isolation.
    """
    # A lead in another workspace answers 404, the same as one that does not
    # exist. The log query is already tenant-scoped, so without this the route
    # answered 200 with an empty list and told the caller their guess was wrong.
    service.get_lead(current_user.tenant_id, lead_id)

    return audit_service.get_lead_timeline(
        lead_id=lead_id,
        tenant_id=current_user.tenant_id,
        limit=limit,
    )