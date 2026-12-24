# app/api/automations.py
"""
Module: Automations API
Context: Trigger, wait, send

Five routes: the rules, one rule, a dry run, the runs a rule has made, and the
one the worker calls to do what is due.

Reading is a viewer's business and changing a rule is a member's, the same line
the rest of the product draws. ``run-due`` is an admin's, because it is the
worker's door and not a screen's.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.permissions import require_admin, require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.models.automation import Automation, AutomationRun
from app.services.automations import (
    ACTIONS,
    AutomationError,
    AutomationNotFound,
    AutomationService,
    TRIGGERS,
)

router = APIRouter()


class TriggerOut(BaseModel):
    """One thing a rule may start from."""

    subject: str
    label: str


class ActionOut(BaseModel):
    """One thing a rule may do, and what it needs to do it."""

    label: str
    needs: List[str] = []


class AutomationFieldsOut(BaseModel):
    """
    The vocabulary the screen is allowed to offer.

    Typed rather than a bare dict, like every other route: a dict response is
    the shape that lets a new key reach the wire by default, and this one is
    read by a select box.
    """

    triggers: Dict[str, TriggerOut]
    actions: Dict[str, ActionOut]


class AutomationOut(BaseModel):
    id: int
    name: str
    trigger: str
    wait_minutes: int
    action: str
    channel: Optional[str] = None
    template_id: Optional[int] = None
    task_title: Optional[str] = None
    enabled: bool


class AutomationIn(BaseModel):
    name: str = Field(..., max_length=120)
    trigger: str
    action: str
    wait_minutes: int = 0
    channel: Optional[str] = None
    template_id: Optional[int] = None
    task_title: Optional[str] = None


class AutomationPatch(BaseModel):
    name: Optional[str] = None
    trigger: Optional[str] = None
    action: Optional[str] = None
    wait_minutes: Optional[int] = None
    channel: Optional[str] = None
    template_id: Optional[int] = None
    task_title: Optional[str] = None
    enabled: Optional[bool] = None


class AutomationRunOut(BaseModel):
    id: int
    automation_id: int
    subject_type: str
    subject_id: int
    due_at: datetime
    state: str
    reason: Optional[str] = None
    ran_at: Optional[datetime] = None


class DryRunIn(BaseModel):
    subject_type: str
    subject_id: int


class DryRunOut(BaseModel):
    automation_id: int
    name: str
    enabled: bool
    trigger: str
    action: str
    subject_type: str
    subject_id: int
    due_at: datetime
    would_run: bool
    allowed: bool
    reason: str


class RunDueOut(BaseModel):
    done: int
    skipped: int
    failed: int


def _out(row: Automation) -> AutomationOut:
    return AutomationOut(
        id=row.id,
        name=row.name,
        trigger=row.trigger,
        wait_minutes=row.wait_minutes,
        action=row.action,
        channel=row.channel,
        template_id=row.template_id,
        task_title=row.task_title,
        enabled=row.enabled,
    )


def _error(exc: AutomationError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/automations/fields", response_model=AutomationFieldsOut)
def automation_fields(current_user: User = Depends(require_viewer())):
    """What a rule may start from and do, so the screen cannot offer the rest."""
    return {"triggers": TRIGGERS, "actions": ACTIONS}


@router.get("/automations", response_model=List[AutomationOut])
def list_automations(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """Every rule in the workspace, by name."""
    return [_out(row) for row in AutomationService(db).list(current_user.tenant_id)]


@router.post("/automations", response_model=AutomationOut, status_code=status.HTTP_201_CREATED)
def create_automation(
    payload: AutomationIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """A new rule, off. Turning it on is a separate, deliberate step."""
    try:
        row = AutomationService(db).create(
            current_user.tenant_id,
            payload.name,
            current_user.id,
            trigger=payload.trigger,
            action=payload.action,
            wait_minutes=payload.wait_minutes,
            channel=payload.channel,
            template_id=payload.template_id,
            task_title=payload.task_title,
        )
    except AutomationError as exc:
        raise _error(exc)
    return _out(row)


@router.patch("/automations/{automation_id}", response_model=AutomationOut)
def update_automation(
    automation_id: int,
    payload: AutomationPatch,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Change the fields that were sent, and re-check the rule as a whole.

    Turning a rule on is this route with ``enabled`` set: a rule is created off,
    so this is the moment somebody decides it should fire.
    """
    try:
        row = AutomationService(db).update(
            current_user.tenant_id, automation_id, **payload.model_dump(exclude_unset=True)
        )
    except AutomationNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except AutomationError as exc:
        raise _error(exc)
    return _out(row)


@router.delete("/automations/{automation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_automation(
    automation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Delete the rule. Its run history goes with it."""
    try:
        AutomationService(db).delete(current_user.tenant_id, automation_id)
    except AutomationNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return None


@router.get("/automations/{automation_id}/runs", response_model=List[AutomationRunOut])
def list_runs(
    automation_id: int,
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    What this rule has done, including what it refused to do and why.

    The rule is looked up in this workspace first, so a stranger's id reads as
    "no such rule" rather than as an empty list - the same answer every other
    route in this product gives for a record that is not yours.
    """
    try:
        AutomationService(db).get(current_user.tenant_id, automation_id)
    except AutomationNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    rows = (
        db.query(AutomationRun)
        .filter(
            AutomationRun.tenant_id == current_user.tenant_id,
            AutomationRun.automation_id == automation_id,
        )
        .order_by(AutomationRun.due_at.desc())
        .limit(limit)
        .all()
    )
    return [
        AutomationRunOut(
            id=row.id,
            automation_id=row.automation_id,
            subject_type=row.subject_type,
            subject_id=row.subject_id,
            due_at=row.due_at,
            state=row.state,
            reason=row.reason,
            ran_at=row.ran_at,
        )
        for row in rows
    ]


@router.post("/automations/{automation_id}/dry-run", response_model=DryRunOut)
def dry_run(
    automation_id: int,
    payload: DryRunIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    What this rule would do to this record right now. Writes nothing.
    """
    try:
        result = AutomationService(db).dry_run(
            current_user.tenant_id, automation_id, payload.subject_type, payload.subject_id
        )
    except AutomationNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except AutomationError as exc:
        raise _error(exc)
    return DryRunOut(**result)


@router.post("/automations/run-due", response_model=RunDueOut)
def run_due(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Do the work that is due. The worker's door.

    No sender is passed here on purpose: sending is a decision that needs a
    provider configured, and this route runs the rules that do not send. A
    send_template run is left pending until a sender is wired, rather than
    pretending to have sent it.
    """
    return AutomationService(db).run_due()
