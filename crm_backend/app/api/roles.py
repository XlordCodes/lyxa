# app/api/roles.py
"""
Module: Role API Router
Context: Pod B - Module 4 (Security)

Exposes endpoints for Role Management (RBAC).
All three endpoints require the admin role: they manage who may use the workspace.
"""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.authentication.router import get_current_user
from app.models.auth import User

# Import Domain Components
from app.schemas.role import RoleCreate, RoleOut, UserRoleAssign
from app.services.rbac_service import RBACService
from app.core.permissions import require_admin  # Ensures only admins can access

router = APIRouter()

# --- Dependency ---
def get_rbac_service(db: Session = Depends(get_db)) -> RBACService:
    """
    Factory dependency to instantiate RBACService with a DB session.
    """
    return RBACService(db)

# --- Endpoints ---

@router.post("/", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
def create_role(
    payload: RoleCreate,
    service: RBACService = Depends(get_rbac_service),
    current_user: User = Depends(require_admin())
):
    """
    Create a role for this workspace.

    Restricted to Admins. Note that only admin, member and viewer are checked by
    the routes; a role created here reads the workspace and writes nothing.
    """
    if current_user.tenant_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Roles belong to a workspace.",
        )

    return service.role_repo.create_role(
        name=payload.name, 
        tenant_id=current_user.tenant_id,
        description=payload.description
    )

@router.get("/", response_model=List[RoleOut])
def list_roles(
    skip: int = 0,
    limit: int = 100,
    service: RBACService = Depends(get_rbac_service),
    current_user: User = Depends(require_admin())
):
    """
    List this workspace's roles.
    Restricted to Admins.
    """
    return service.role_repo.list_roles(tenant_id=current_user.tenant_id, skip=skip, limit=limit)

@router.post("/users/{user_id}/assign", response_model=RoleOut)
def assign_role_to_user(
    user_id: int,
    payload: UserRoleAssign,
    service: RBACService = Depends(get_rbac_service),
    current_user: User = Depends(require_admin())
):
    """
    Assign a role to a specific user in the caller's own workspace.
    Example: Make User #5 a 'member'.
    Restricted to Admins.

    The target user must belong to the caller's workspace; an id from another
    workspace is reported as not found.
    """
    # 1. Update User Role
    updated_user = service.assign_role_by_name(user_id, payload.role_name, tenant_id=current_user.tenant_id)
    
    # 2. Return the assigned role details
    # We rely on the relationship being loaded or fetch it directly
    if not updated_user.role:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, 
            detail="Role assignment failed internally."
        )
        
    return updated_user.role