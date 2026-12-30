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

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import database, models
from app.core.owners import require_owner
from app.services import platform_console

router = APIRouter(tags=["Platform"])


class OwnerOut(BaseModel):
    id: int
    email: str
    name: str | None = None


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


@router.get("/me", response_model=OwnerOut)
def whoami(current_user: models.User = Depends(require_owner)):
    """Who this console session is. A normal session never gets here."""
    return OwnerOut(id=current_user.id, email=current_user.email, name=current_user.name)


@router.get("/workspaces", response_model=List[WorkspaceOut])
def list_workspaces(
    owner_db: Session = Depends(database.get_owner_db),
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(require_owner),
):
    """
    Every workspace: its plan, what it is using, and when it last did anything.

    Two sessions, on purpose. The rows come from the console's own connection,
    which is the only one allowed to read across workspaces. The record of the
    reading is written on the app's connection, because it names a workspace
    rather than reading one - and because the console's record must be written by
    the same path every request takes, not only by requests that happen to hold
    the privileged pool.
    """
    rows = platform_console.list_workspaces(owner_db)
    platform_console.record_access(db, current_user.id, action="list")
    db.commit()
    return [WorkspaceOut(**row) for row in rows]
