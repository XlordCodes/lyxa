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

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app import models
from app.core.owners import require_owner

router = APIRouter(tags=["Platform"])


class OwnerOut(BaseModel):
    id: int
    email: str
    name: str | None = None


@router.get("/me", response_model=OwnerOut)
def whoami(current_user: models.User = Depends(require_owner)):
    """Who this console session is. A normal session never gets here."""
    return OwnerOut(id=current_user.id, email=current_user.email, name=current_user.name)
