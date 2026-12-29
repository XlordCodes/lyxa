# app/api/sales_targets.py
"""
Sales targets: what the workspace is trying to sell in a period, and what it did.

Read for any member, written by an admin or a member - the same rule the rest of
the pipeline follows, where a rep can set the number they are measured against
and the trail says who did.
"""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.errors import Refusal
from app.core.permissions import require_member
from app.database import get_db
from app.models.auth import User
from app.schemas.sales_targets import TargetIn, TargetOut, TargetProgressOut
from app.services import sales_targets

router = APIRouter()


@router.get("/targets", response_model=List[TargetOut])
def list_targets(
    owner_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """The targets this workspace has set, newest period first."""
    return sales_targets.list_targets(db, current_user.tenant_id, owner_id=owner_id)


@router.get("/targets/progress", response_model=List[TargetProgressOut])
def targets_progress(
    owner_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Every target with what has been won against it.

    The percentage and the gap are computed on the server, so the deals screen and
    a report cannot disagree about the same target.
    """
    return sales_targets.progress(db, current_user.tenant_id, owner_id=owner_id)


@router.post("/targets", response_model=TargetOut, status_code=status.HTTP_201_CREATED)
def set_target(
    payload: TargetIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Set the target for a period. Setting it again replaces it.

    Two targets for one period is a question with two answers, and whichever a
    screen picked would be a coin toss.
    """
    try:
        return sales_targets.set_target(
            db,
            current_user.tenant_id,
            period_start=payload.period_start,
            period_end=payload.period_end,
            amount_cents=payload.amount_cents,
            owner_id=payload.owner_id,
            currency=payload.currency,
            actor_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.delete("/targets/{target_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_target(
    target_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Remove a target the workspace set. It answers 204: there is nothing to return."""
    try:
        sales_targets.delete_target(db, current_user.tenant_id, target_id)
    except Refusal as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
