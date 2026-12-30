# app/api/platform.py
"""
The platform console: the owner's view across workspaces.

Mounted at /v1/api/platform, its own path, behind ``require_owner``. This slice
carries the door and nothing behind it yet - the workspace list, suspend and the
support view come next - so the first thing it proves is that the door holds:
every route here answers a normal session with 403 and no session with 401.

Every workspace an owner opens will be written down, because reading a customer's
data has to be answerable afterwards. That record starts with the list in the next
slice; the shape is already fixed here so the first route that reads anything
cannot ship without it.
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import database, models
from app.core.owners import require_owner
from app.services import platform_console

router = APIRouter(tags=["Platform"])


class OwnerOut(BaseModel):
    id: int
    email: str
    name: str | None = None


class SuspensionIn(BaseModel):
    """Why this workspace is being closed. Optional, and kept if given."""

    reason: Optional[str] = Field(default=None, max_length=200)


class WorkspaceStateOut(BaseModel):
    """A workspace and whether it is open. What suspend and reinstate answer."""

    id: int
    name: str
    suspended_at: Optional[datetime] = None
    suspended_reason: Optional[str] = None


class WorkspaceOut(BaseModel):
    id: int
    name: str
    plan: str
    plan_name: str
    seats_people: int
    seats_pending: int
    seats_included: int
    created_at: Optional[datetime] = None
    last_activity: Optional[datetime] = None
    suspended_at: Optional[datetime] = None
    suspended_reason: Optional[str] = None


@router.get("/me", response_model=OwnerOut)
def whoami(current_user: models.User = Depends(require_owner)):
    """Who this console session is. A normal session never gets here."""
    return OwnerOut(id=current_user.id, email=current_user.email, name=current_user.name)


@router.get("/workspaces", response_model=List[WorkspaceOut])
def list_workspaces(
    owner_db: Session = Depends(database.get_owner_db),
    current_user: models.User = Depends(require_owner),
):
    """
    Every workspace: its plan, what it is using, and when it last did anything.

    One session for both the rows and the record of reading them. The console's
    connection is the only one the ``console_only`` policy admits to the access
    log, and committing once means the list that was shown and the list that was
    written down cannot come apart.
    """
    rows = platform_console.list_workspaces(owner_db)
    platform_console.record_access(owner_db, current_user.id, action="list")
    owner_db.commit()
    return [WorkspaceOut(**row) for row in rows]


def _state(tenant: models.Tenant) -> WorkspaceStateOut:
    return WorkspaceStateOut(
        id=tenant.id,
        name=tenant.name,
        suspended_at=tenant.suspended_at,
        suspended_reason=tenant.suspended_reason,
    )


@router.post("/workspaces/{tenant_id}/suspend", response_model=WorkspaceStateOut)
def suspend_workspace(
    tenant_id: int,
    body: Optional[SuspensionIn] = None,
    owner_db: Session = Depends(database.get_owner_db),
    current_user: models.User = Depends(require_owner),
):
    """
    Close a workspace to its own people. Its data is untouched.

    The access record and the suspension commit together, so a workspace cannot
    end up closed with nobody named for having closed it.
    """
    try:
        tenant = platform_console.suspend(
            owner_db, current_user.id, tenant_id, reason=(body.reason if body else None)
        )
    except platform_console.NoSuchWorkspace:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="There is no workspace with that id.",
        )
    owner_db.commit()
    return _state(tenant)


@router.post("/workspaces/{tenant_id}/reinstate", response_model=WorkspaceStateOut)
def reinstate_workspace(
    tenant_id: int,
    owner_db: Session = Depends(database.get_owner_db),
    current_user: models.User = Depends(require_owner),
):
    """Open a workspace again, and write that down too."""
    try:
        tenant = platform_console.reinstate(owner_db, current_user.id, tenant_id)
    except platform_console.NoSuchWorkspace:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="There is no workspace with that id.",
        )
    owner_db.commit()
    return _state(tenant)
