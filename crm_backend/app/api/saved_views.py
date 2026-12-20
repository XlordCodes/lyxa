# app/api/saved_views.py
"""
Module: Saved Views API
Context: The list screens

Four routes: what views exist on a screen, saving the filters you are looking at,
renaming or re-saving one, and deleting one. Reading is a viewer's business - a
view shows nothing a viewer could not already see - and changing one is a
member's, because a view belongs to the workspace and everyone sees it.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.models.saved_view import SavedView
from app.services.saved_views import (
    ENTITIES,
    SavedViewError,
    SavedViewNotFound,
    SavedViewService,
    VOCABULARY,
)

router = APIRouter()


class SavedViewFieldsOut(BaseModel):
    """What each screen may save, keyed by screen."""

    screens: Dict[str, Dict[str, str]]


class SavedViewOut(BaseModel):
    id: int
    entity: str
    name: str
    filters: Dict[str, Any]
    created_at: Optional[datetime] = None


class SavedViewIn(BaseModel):
    entity: str = Field(..., description="leads, deals or contacts")
    name: str = Field(..., max_length=80)
    filters: Optional[Dict[str, Any]] = None


class SavedViewPatch(BaseModel):
    name: Optional[str] = Field(None, max_length=80)
    filters: Optional[Dict[str, Any]] = None


def _out(row: SavedView) -> SavedViewOut:
    return SavedViewOut(
        id=row.id,
        entity=row.entity,
        name=row.name,
        filters=row.filters or {},
        created_at=row.created_at,
    )


def _error(exc: SavedViewError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/saved-views/fields", response_model=SavedViewFieldsOut)
def saved_view_fields(current_user: User = Depends(require_viewer())):
    """
    What each screen may save.

    The screen builds its "save this view" form from this, so it cannot offer a
    filter the API would refuse. Signed in, because it describes this product's
    own vocabulary and nothing outside needs it.
    """
    return {"screens": VOCABULARY}


@router.get("/saved-views", response_model=List[SavedViewOut])
def list_saved_views(
    entity: Optional[str] = Query(None, description="Only this screen's views"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """The views on one screen, or on all three."""
    try:
        rows = SavedViewService(db).list(current_user.tenant_id, entity)
    except SavedViewError as exc:
        raise _error(exc)
    return [_out(row) for row in rows]


@router.post("/saved-views", response_model=SavedViewOut, status_code=status.HTTP_201_CREATED)
def create_saved_view(
    payload: SavedViewIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Save the filters you are looking at, under a name."""
    try:
        row = SavedViewService(db).create(
            current_user.tenant_id,
            payload.entity,
            payload.name,
            payload.filters,
            current_user.id,
        )
    except SavedViewError as exc:
        raise _error(exc)
    return _out(row)


@router.patch("/saved-views/{view_id}", response_model=SavedViewOut)
def update_saved_view(
    view_id: int,
    payload: SavedViewPatch,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Rename a view, or replace the filters it holds with the ones on screen."""
    try:
        row = SavedViewService(db).update(
            current_user.tenant_id, view_id, payload.name, payload.filters
        )
    except SavedViewNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except SavedViewError as exc:
        raise _error(exc)
    return _out(row)


@router.delete("/saved-views/{view_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved_view(
    view_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Delete a view. The records it pointed at are untouched."""
    try:
        SavedViewService(db).delete(current_user.tenant_id, view_id)
    except SavedViewNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return None


#: Exposed for the test that proves the screen and the API share one vocabulary.
__all__ = ["router", "ENTITIES", "VOCABULARY"]
