# app/api/roles.py
"""
Module: Role API Router
Context: Pod B - Module 4 (Security)

Exposes endpoints for Role Management (RBAC).
All three endpoints require the admin role: they manage who may use the workspace.
"""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Header
from sqlalchemy.orm import Session

from app.database import get_db
from app.authentication.router import get_current_user
from app.models.auth import User

# Import Domain Components
from app.schemas.role import AssignmentOut, AssignmentUpdate, RoleCreate, RoleOut, UserRoleAssign
from app.services.rbac_service import RBACService
from app.core.permissions import require_admin, require_member  # Ensures only admins can access
from app.core.reauth import CONFIRM_HEADER, require_password
from app.core.errors import Refusal
from app.core.roles import ALL_ROLES, ROLE_ADMIN, ROLE_DESCRIPTIONS, takes_work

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
    Create one of the workspace's three roles.

    Restricted to Admins.

    The name has to be one the routes actually check - admin, member or viewer,
    from app.core.roles. A role with any other name grants nothing: it reads and
    writes nothing, so it would look like the invitation worked and then leave
    the user unable to do anything. Rejected rather than stored.
    """
    if current_user.tenant_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Roles belong to a workspace.",
        )

    name = (payload.name or "").strip().lower()
    if name not in ALL_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"'{payload.name}' is not a role this workspace uses. "
                f"Valid roles: {', '.join(ALL_ROLES)}."
            ),
        )

    existing = service.role_repo.get_by_name(name, tenant_id=current_user.tenant_id)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This workspace already has the '{name}' role.",
        )

    role = service.role_repo.create_role(
        name=name,
        tenant_id=current_user.tenant_id,
        description=payload.description or ROLE_DESCRIPTIONS[name],
    )
    # A role is a grant of authority. One appearing in a workspace used to leave
    # nothing in the trail at all, which is the same hole the export had: a thing
    # that changes who can do what, with no record of it. The repo flushes, so
    # the row and the role land in this one commit.
    from app.services.audit_service import AuditService

    AuditService(service.db).log_event(
        actor_id=current_user.id,
        entity="Role",
        entity_id=role.id,
        action="create",
        changes={"name": {"old": None, "new": role.name}},
        tenant_id=current_user.tenant_id,
    )
    service.db.commit()
    return role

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
    confirm_password: Optional[str] = Header(None, alias=CONFIRM_HEADER),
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
    # Handing somebody a role is a transfer of authority, which is the other
    # half of what a stolen session would be used for.
    require_password(current_user, confirm_password)

    # 1. Update User Role
    updated_user = service.assign_role_by_name(
        user_id,
        payload.role_name,
        tenant_id=current_user.tenant_id,
        actor_id=current_user.id,
    )
    
    # 2. Return the assigned role details
    # We rely on the relationship being loaded or fetch it directly
    if not updated_user.role:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, 
            detail="Role assignment failed internally."
        )
        
    return updated_user.role



@router.patch("/users/{user_id}/assignment", response_model=AssignmentOut)
def set_assignment(
    user_id: int,
    payload: AssignmentUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Where one person stands with the round robin.

    Two separate questions, and they belong to different people:

    * **Available or Away** is the person's own, because only they know they are
      on leave this week. An admin can set it for somebody else.
    * **Whether the rule covers them** is an admin's, because it is a decision
      about the workspace rather than about the week.

    A viewer cannot be Available: they read a lead and change nothing, so the
    round robin never deals them one.
    """
    is_admin = current_user.role is not None and current_user.role.name == ROLE_ADMIN
    if not is_admin and user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That person is not in this workspace.",
        )

    user = (
        db.query(User)
        .filter(User.id == user_id, User.tenant_id == current_user.tenant_id)
        .first()
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That person is not in this workspace.",
        )

    if payload.in_lead_pool is not None and not is_admin:
        raise Refusal("Only an admin can change who the round robin covers.")

    if payload.status is not None:
        if payload.status == "available" and not takes_work(
            user.role.name if user.role is not None else None
        ):
            raise Refusal("A viewer cannot be given leads. Change their role first.")
        user.assignment_status = payload.status
    if payload.in_lead_pool is not None:
        user.in_lead_pool = bool(payload.in_lead_pool)

    db.commit()
    db.refresh(user)
    return AssignmentOut(
        user_id=user.id,
        status=user.assignment_status,
        in_lead_pool=user.in_lead_pool,
    )
