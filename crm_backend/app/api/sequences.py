# app/api/sequences.py
"""
Email sequences: several steps, waits between them, and a way to stop.

The routes are the same shape as the automations', because a sequence is the same
idea with a list of steps: create it, set its steps, switch it on, watch what
happened. Nothing sends anything until somebody turns it on.
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.errors import Refusal
from app.core.permissions import require_member
from app.database import get_db
from app.models.auth import User
from app.models.automation import SequenceRun
from app.schemas.sequences import (
    SequenceEnableIn,
    SequenceIn,
    SequenceOut,
    SequenceRunDueOut,
    SequenceRunOut,
    SequenceStepOut,
    SequenceStepsIn,
)
from app.services.sequences import SequenceNotFound, SequenceService

router = APIRouter()


def _out(service: SequenceService, sequence) -> SequenceOut:
    """A sequence with its steps, in order."""
    return SequenceOut(
        id=sequence.id,
        name=sequence.name,
        trigger=sequence.trigger,
        enabled=bool(sequence.enabled),
        created_at=sequence.created_at,
        steps=[SequenceStepOut.model_validate(step) for step in service.steps(sequence.id)],
    )


@router.get("/sequences", response_model=List[SequenceOut])
def list_sequences(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Every sequence this workspace has, newest first, with its steps."""
    service = SequenceService(db)
    return [_out(service, sequence) for sequence in service.list(current_user.tenant_id)]


@router.post("/sequences", response_model=SequenceOut, status_code=status.HTTP_201_CREATED)
def create_sequence(
    payload: SequenceIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """A new sequence, off, with no steps yet."""
    service = SequenceService(db)
    try:
        sequence = service.create(
            current_user.tenant_id,
            name=payload.name,
            trigger=payload.trigger,
            actor_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _out(service, sequence)


@router.put("/sequences/{sequence_id}/steps", response_model=SequenceOut)
def set_sequence_steps(
    sequence_id: int,
    payload: SequenceStepsIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Replace the whole list of steps.

    Wholesale because a sequence's meaning is its order: editing one step in place
    while the next still points at where it used to be is how a drip sends the
    same message twice.
    """
    service = SequenceService(db)
    try:
        sequence = service.set_steps(
            current_user.tenant_id,
            sequence_id,
            [step.model_dump() for step in payload.steps],
        )
    except SequenceNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _out(service, sequence)


@router.post("/sequences/{sequence_id}/enabled", response_model=SequenceOut)
def set_sequence_enabled(
    sequence_id: int,
    payload: SequenceEnableIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Switch a sequence on or off. One with no steps cannot be switched on."""
    service = SequenceService(db)
    try:
        sequence = service.enable(current_user.tenant_id, sequence_id, enabled=payload.enabled)
    except SequenceNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _out(service, sequence)


@router.get("/sequences/{sequence_id}/runs", response_model=List[SequenceRunOut])
def list_sequence_runs(
    sequence_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """What happened in this sequence, newest first, with the reason on each row."""
    service = SequenceService(db)
    try:
        service.get(current_user.tenant_id, sequence_id)
    except SequenceNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return (
        db.query(SequenceRun)
        .filter(
            SequenceRun.sequence_id == sequence_id,
            SequenceRun.tenant_id == current_user.tenant_id,
        )
        .order_by(SequenceRun.due_at.desc())
        .limit(200)
        .all()
    )


@router.post("/sequences/run-due", response_model=SequenceRunDueOut)
def run_due(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Do the steps that are due.

    A step is only sent when the customer has not replied and has not paid since
    the run began, and the consent gate is asked at send time. Every one of those
    answers is written on the row, so "why did nobody get step two" is a question
    with an answer.
    """
    service = SequenceService(db)
    counts = service.run_due()
    return SequenceRunDueOut(**counts)
