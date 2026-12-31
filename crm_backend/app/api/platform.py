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
from app.core.errors import Refusal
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


class SupportOpenIn(BaseModel):
    """Why this workspace is being opened. Required: a reason nobody typed is none."""

    reason: str = Field(min_length=3, max_length=200)


class SupportSessionOut(BaseModel):
    """The window that was opened: which session, and when it shuts."""

    session_id: int
    reason: str
    expires_at: datetime


class SupportPersonOut(BaseModel):
    id: int
    name: Optional[str] = None
    email: str
    role: Optional[str] = None


class SupportCountsOut(BaseModel):
    contacts: int
    companies: int
    deals: int
    invoices: int
    products: int
    tasks: int


class SupportClosedOut(BaseModel):
    """The window that was shut, and when."""

    session_id: int
    closed_at: Optional[datetime] = None


class SupportViewOut(BaseModel):
    """One workspace as its own people would recognise it. Read only."""

    id: int
    name: str
    plan: str
    plan_name: str
    currency: str
    created_at: Optional[datetime] = None
    suspended_at: Optional[datetime] = None
    suspended_reason: Optional[str] = None
    last_activity: Optional[datetime] = None
    people: List[SupportPersonOut]
    counts: SupportCountsOut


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


def _no_workspace() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="There is no workspace with that id.",
    )


def _window_closed() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="This support view is closed. Open it again to look at the business.",
    )


@router.post("/workspaces/{tenant_id}/support", response_model=SupportSessionOut)
def open_support_view(
    tenant_id: int,
    body: SupportOpenIn,
    owner_db: Session = Depends(database.get_owner_db),
    current_user: models.User = Depends(require_owner),
):
    """
    Open a window on one workspace, for a stated reason, for half an hour.

    Support is the one place the console reads a customer's actual data, so it is
    a session with an end rather than an ability that stays switched on. There is
    no route here that writes, sends or deletes anything in the workspace: looking
    is the whole of the power.
    """
    try:
        session = platform_console.open_support(owner_db, current_user.id, tenant_id, body.reason)
    except platform_console.NoSuchWorkspace:
        raise _no_workspace()
    except Refusal:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A support view needs a reason.",
        )
    owner_db.commit()
    return SupportSessionOut(
        session_id=session.id, reason=session.reason, expires_at=session.expires_at
    )


@router.get("/workspaces/{tenant_id}/support/{session_id}", response_model=SupportViewOut)
def read_support_view(
    tenant_id: int,
    session_id: int,
    owner_db: Session = Depends(database.get_owner_db),
    current_user: models.User = Depends(require_owner),
):
    """The workspace, while the window is open. Every refusal looks the same."""
    try:
        platform_console.require_open_support(owner_db, session_id, current_user.id, tenant_id)
        view = platform_console.support_view(owner_db, tenant_id)
    except platform_console.NoSuchWorkspace:
        raise _no_workspace()
    except platform_console.SupportClosed:
        raise _window_closed()
    return SupportViewOut(**view)


@router.post("/workspaces/{tenant_id}/support/{session_id}/close", response_model=SupportClosedOut)
def close_support_view(
    tenant_id: int,
    session_id: int,
    owner_db: Session = Depends(database.get_owner_db),
    current_user: models.User = Depends(require_owner),
):
    """Shut the window early. The row stays; only the ability ends."""
    session = platform_console.close_support(owner_db, session_id, current_user.id)
    owner_db.commit()
    if session is None:
        raise _window_closed()
    return SupportClosedOut(session_id=session.id, closed_at=session.closed_at)
