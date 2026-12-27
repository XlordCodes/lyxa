# app/api/deal_stages.py
"""
The workspace's board: the stages a deal moves through.

Mounted at /v1/api/stages rather than under /deals so a stage id can never be read
as a deal id. Reading is open to anyone in the workspace; changing the board is an
admin's decision, because a rename changes what every report says.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.errors import Refusal
from app.core.permissions import require_admin, require_viewer
from app.database import get_db
from app.models.auth import User
from app.services import deal_stages

router = APIRouter()


class StageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    position: int
    probability: Optional[int] = None
    is_won: bool
    is_closed: bool


class StageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=60)
    position: Optional[int] = Field(default=None, ge=0)
    probability: Optional[int] = Field(default=None, ge=0, le=100)
    is_won: bool = False
    is_closed: bool = False


class StageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    position: Optional[int] = Field(default=None, ge=0)
    probability: Optional[int] = Field(default=None, ge=0, le=100)
    is_won: Optional[bool] = None
    is_closed: Optional[bool] = None


@router.get("", response_model=List[StageOut])
def list_stages(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """This workspace's stages, left to right."""
    return deal_stages.stages_for(db, current_user.tenant_id)


@router.post("", response_model=StageOut, status_code=status.HTTP_201_CREATED)
def create_stage(
    payload: StageIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """Add a column to the board."""
    try:
        stage = deal_stages.create_stage(
            db,
            current_user.tenant_id,
            payload.name,
            position=payload.position,
            probability=payload.probability,
            is_won=payload.is_won,
            is_closed=payload.is_closed,
        )
        db.commit()
    except Refusal as refused:
        db.rollback()
        raise HTTPException(status_code=refused.status_code, detail=str(refused))
    return stage


@router.patch("/{stage_id}", response_model=StageOut)
def update_stage(
    stage_id: int,
    payload: StageUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """Rename, reorder, or change what a stage means. Deals follow the row."""
    try:
        stage = deal_stages.update_stage(
            db, current_user.tenant_id, stage_id, **payload.model_dump(exclude_unset=True)
        )
        db.commit()
    except Refusal as refused:
        db.rollback()
        raise HTTPException(status_code=refused.status_code, detail=str(refused))
    return stage


@router.delete(
    "/{stage_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_stage(
    stage_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
) -> Response:
    """Take a column off the board. Refused, naming the count, while deals are in it."""
    try:
        deal_stages.delete_stage(db, current_user.tenant_id, stage_id)
        db.commit()
    except Refusal as refused:
        db.rollback()
        raise HTTPException(status_code=refused.status_code, detail=str(refused))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
