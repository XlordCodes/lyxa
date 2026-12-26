# app/api/recurring.py
"""
Recurring invoices over HTTP: the standing instruction, its lines, and its history.

Reads are a member's, not a viewer's, for the same reason the dunning list is: it
carries what each customer is billed and when. Writes are a member's, and every
one of them is audited, because "who changed the retainer to 40,000" is a question
that gets asked.

Two routes exist for the unhappy path rather than for convenience: pausing a
schedule, and running one now. A workspace that has fixed the address a refusal
complained about should not have to wait for tomorrow morning's sweep.
"""

import logging
from datetime import date
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import clock
from app.core.permissions import require_member
from app.database import get_db
from app.models.auth import User
from app.models.crm import Contact
from app.models.finance import Invoice
from app.models.recurring import (
    ACTIVE,
    ENDED,
    FREQUENCIES,
    PAUSED,
    InvoiceSchedule,
    InvoiceScheduleItem,
    InvoiceScheduleRun,
)
from app.services import recurring_invoices
from app.services.audit_service import AuditService
from app.core.money import sum_lines

logger = logging.getLogger(__name__)

router = APIRouter()


class ScheduleLineIn(BaseModel):
    """One line of a schedule: what is billed, how much, and its GST fields."""

    description: str = Field(..., min_length=1, max_length=500)
    quantity: Decimal = Field(Decimal("1"), gt=0)
    unit_price: Decimal = Field(..., ge=0)
    hsn_sac: Optional[str] = Field(None, max_length=8)
    unit: Optional[str] = Field(None, max_length=16)
    tax_rate_bp: int = Field(0, ge=0, le=10000)


class ScheduleLineOut(ScheduleLineIn):
    """A line as it comes back, with the id a screen needs to edit it."""

    id: int


class ScheduleIn(BaseModel):
    """A new schedule: who is billed, how often, from when, and for what."""

    name: str = Field(..., min_length=1, max_length=200)
    contact_id: int
    frequency: str
    interval_count: int = Field(1, ge=1, le=24)
    start_on: date
    end_on: Optional[date] = None
    due_in_days: int = Field(15, ge=0, le=365)
    send_email: bool = False
    items: List[ScheduleLineIn] = Field(default_factory=list)


class ScheduleUpdateIn(BaseModel):
    """A partial change: only the fields that are present are applied."""

    name: Optional[str] = Field(None, min_length=1, max_length=200)
    frequency: Optional[str] = None
    interval_count: Optional[int] = Field(None, ge=1, le=24)
    end_on: Optional[date] = None
    due_in_days: Optional[int] = Field(None, ge=0, le=365)
    send_email: Optional[bool] = None
    status: Optional[str] = None
    items: Optional[List[ScheduleLineIn]] = None


class RunOut(BaseModel):
    """One entry in the history: when it ran, what came of it, and the invoice."""

    run_on: date
    status: str
    invoice_id: Optional[int] = None
    detail: Optional[str] = None


class ScheduleOut(BaseModel):
    """A schedule as the list draws it: the next run, whether it is due, the total."""

    id: int
    name: str
    contact_id: int
    contact_name: Optional[str] = None
    frequency: str
    interval_count: int
    start_on: date
    next_run_on: date
    end_on: Optional[date] = None
    due_in_days: int
    send_email: bool
    status: str
    last_error: Optional[str] = None
    last_invoice_id: Optional[int] = None
    is_due: bool = False
    total: str = "0"


class ScheduleDetailOut(ScheduleOut):
    """A schedule with its lines and its recent runs."""

    items: List[ScheduleLineOut] = Field(default_factory=list)
    runs: List[RunOut] = Field(default_factory=list)


def _get(db: Session, tenant_id: int, schedule_id: int) -> InvoiceSchedule:
    """
    The schedule, or a 404.

    Scoped to the caller's workspace by the query rather than checked after it,
    so another workspace's id is the same answer as an id that does not exist.
    """
    schedule = (
        db.query(InvoiceSchedule)
        .filter(InvoiceSchedule.id == schedule_id, InvoiceSchedule.tenant_id == tenant_id)
        .first()
    )
    if schedule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    return schedule


def _total(schedule: InvoiceSchedule) -> Decimal:
    """
    The sum of the lines: quantity times unit price.

    Tax is not in this number. The lines carry a tax rate and the invoice adds
    it when the invoice is issued, so this total and the invoice's total are not
    the same figure for a taxed line.
    """
    # Rounded line by line, by the same function the invoice uses: a schedule that
    # showed one total and issued an invoice with another was the drift this
    # removes. See app/core/money.py.
    return sum_lines(schedule.items)


def _out(db: Session, schedule: InvoiceSchedule, today: date) -> ScheduleOut:
    """
    One schedule in the list shape.

    ``is_due`` is an active schedule whose next run is on or before ``today``;
    the date is passed in so every row in one response is judged against the
    same day.
    """
    contact = db.query(Contact).filter(Contact.id == schedule.contact_id).first()
    return ScheduleOut(
        id=schedule.id,
        name=schedule.name,
        contact_id=schedule.contact_id,
        contact_name=contact.name if contact else None,
        frequency=schedule.frequency,
        interval_count=schedule.interval_count,
        start_on=schedule.start_on,
        next_run_on=schedule.next_run_on,
        end_on=schedule.end_on,
        due_in_days=schedule.due_in_days,
        send_email=schedule.send_email,
        status=schedule.status,
        last_error=schedule.last_error,
        last_invoice_id=schedule.last_invoice_id,
        is_due=schedule.status == ACTIVE and schedule.next_run_on <= today,
        total=str(_total(schedule)),
    )


def _detail(db: Session, schedule: InvoiceSchedule, today: date) -> ScheduleDetailOut:
    """The schedule with its lines and its last 24 runs, newest first."""
    runs = (
        db.query(InvoiceScheduleRun)
        .filter(InvoiceScheduleRun.schedule_id == schedule.id)
        .order_by(InvoiceScheduleRun.run_on.desc())
        .limit(24)
        .all()
    )
    return ScheduleDetailOut(
        **_out(db, schedule, today).model_dump(),
        items=[
            ScheduleLineOut(
                id=item.id,
                description=item.description,
                quantity=item.quantity,
                unit_price=item.unit_price,
                hsn_sac=item.hsn_sac,
                unit=item.unit,
                tax_rate_bp=item.tax_rate_bp,
            )
            for item in schedule.items
        ],
        runs=[
            RunOut(
                run_on=run.run_on, status=run.status, invoice_id=run.invoice_id, detail=run.detail
            )
            for run in runs
        ],
    )


def _check_frequency(frequency: str) -> str:
    """The cadence, or a 422 that lists the ones the sweep knows."""
    if frequency not in FREQUENCIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"'{frequency}' is not a cadence. Use one of: {', '.join(FREQUENCIES)}.",
        )
    return frequency


def _replace_items(db: Session, schedule: InvoiceSchedule, items: List[ScheduleLineIn]) -> None:
    """
    Replace every line on the schedule with the list given.

    The old rows are deleted and the new ones added, which is what makes an edit
    a whole list rather than a diff of it. An empty list is refused, in the
    words the error uses: a schedule with no lines has nothing to bill.
    """
    if not items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A schedule needs at least one line, or it has nothing to bill.",
        )
    for item in list(schedule.items):
        db.delete(item)
    db.flush()
    for item in items:
        db.add(
            InvoiceScheduleItem(
                schedule_id=schedule.id,
                tenant_id=schedule.tenant_id,
                description=item.description,
                quantity=item.quantity,
                unit_price=item.unit_price,
                hsn_sac=item.hsn_sac,
                unit=item.unit,
                tax_rate_bp=item.tax_rate_bp,
            )
        )


@router.get("/finance/recurring-invoices", response_model=List[ScheduleOut])
def list_schedules(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Every schedule in the workspace, soonest next run first."""
    today = clock.today()
    schedules = (
        db.query(InvoiceSchedule)
        .filter(InvoiceSchedule.tenant_id == current_user.tenant_id)
        .order_by(InvoiceSchedule.next_run_on, InvoiceSchedule.id)
        .all()
    )
    return [_out(db, schedule, today) for schedule in schedules]


@router.post(
    "/finance/recurring-invoices", response_model=ScheduleDetailOut, status_code=status.HTTP_201_CREATED
)
def create_schedule(
    payload: ScheduleIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Create a schedule for one of this workspace's contacts.

    The first run is the start date: ``next_run_on`` begins there and the sweep
    moves it on. An end date before the start is refused, because the schedule
    would be created and then never issue.
    """
    _check_frequency(payload.frequency)
    contact = (
        db.query(Contact)
        .filter(Contact.id == payload.contact_id, Contact.tenant_id == current_user.tenant_id)
        .first()
    )
    if contact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
    if payload.end_on and payload.end_on < payload.start_on:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The end date is before the first run, so the schedule would never issue.",
        )

    schedule = InvoiceSchedule(
        tenant_id=current_user.tenant_id,
        name=payload.name.strip(),
        contact_id=contact.id,
        frequency=payload.frequency,
        interval_count=payload.interval_count,
        start_on=payload.start_on,
        next_run_on=payload.start_on,
        end_on=payload.end_on,
        due_in_days=payload.due_in_days,
        send_email=payload.send_email,
        status=ACTIVE,
        created_by=current_user.id,
    )
    db.add(schedule)
    db.flush()
    _replace_items(db, schedule, payload.items)

    AuditService(db).log_event(
        actor_id=current_user.id,
        entity="InvoiceSchedule",
        entity_id=schedule.id,
        action="created",
        changes={"name": {"old": None, "new": schedule.name}},
        tenant_id=current_user.tenant_id,
    )
    db.commit()
    db.refresh(schedule)
    return _detail(db, schedule, clock.today())


@router.get("/finance/recurring-invoices/{schedule_id}", response_model=ScheduleDetailOut)
def read_schedule(
    schedule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """One schedule with its lines and its recent runs."""
    schedule = _get(db, current_user.tenant_id, schedule_id)
    return _detail(db, schedule, clock.today())


@router.patch("/finance/recurring-invoices/{schedule_id}", response_model=ScheduleDetailOut)
def update_schedule(
    schedule_id: int,
    payload: ScheduleUpdateIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Change the schedule. The lines apply to the next invoice, never to one sent.

    Resuming is the same route with ``status: active``: it is the other half of
    the pause a refused run causes, and a workspace that has fixed the reason
    should not have to delete and recreate the schedule.
    """
    schedule = _get(db, current_user.tenant_id, schedule_id)
    changed = []

    if payload.name is not None and payload.name.strip() != schedule.name:
        schedule.name = payload.name.strip()
        changed.append("name")
    if payload.frequency is not None:
        schedule.frequency = _check_frequency(payload.frequency)
        changed.append("frequency")
    if payload.interval_count is not None:
        schedule.interval_count = payload.interval_count
        changed.append("interval_count")
    if payload.end_on is not None:
        if payload.end_on < schedule.start_on:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The end date is before the first run, so the schedule would never issue.",
            )
        schedule.end_on = payload.end_on
        changed.append("end_on")
    if payload.due_in_days is not None:
        schedule.due_in_days = payload.due_in_days
        changed.append("due_in_days")
    if payload.send_email is not None:
        schedule.send_email = payload.send_email
        changed.append("send_email")
    if payload.status is not None:
        if payload.status not in (ACTIVE, PAUSED, ENDED):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A schedule is active, paused or ended.",
            )
        schedule.status = payload.status
        if payload.status == ACTIVE:
            # Resuming clears the reason it stopped: leaving it would show a
            # running schedule with a failure on it.
            schedule.last_error = None
        changed.append("status")
    if payload.items is not None:
        _replace_items(db, schedule, payload.items)
        changed.append("items")

    if changed:
        AuditService(db).log_event(
            actor_id=current_user.id,
            entity="InvoiceSchedule",
            entity_id=schedule.id,
            action="updated",
            changes={name: {"old": None, "new": "changed"} for name in changed},
            tenant_id=current_user.tenant_id,
        )
        db.commit()
        db.refresh(schedule)
    return _detail(db, schedule, clock.today())


@router.delete("/finance/recurring-invoices/{schedule_id}", response_model=ScheduleOut)
def end_schedule(
    schedule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Stop a schedule for good.

    Ended, not deleted: the invoices it issued stay, and the runs that explain them
    stay with it. A workspace that wants the history gone can delete the invoices.
    """
    schedule = _get(db, current_user.tenant_id, schedule_id)
    before = schedule.status
    schedule.status = ENDED
    AuditService(db).log_event(
        actor_id=current_user.id,
        entity="InvoiceSchedule",
        entity_id=schedule.id,
        action="ended",
        changes={"status": {"old": before, "new": ENDED}},
        tenant_id=current_user.tenant_id,
    )
    db.commit()
    db.refresh(schedule)
    return _out(db, schedule, clock.today())


@router.post("/finance/recurring-invoices/{schedule_id}/run-now", response_model=ScheduleDetailOut)
def run_now(
    schedule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Issue this schedule's invoice now, whatever today's date is.

    The same function the sweep calls, so the button and the clock cannot behave
    differently. A refusal comes back as the issuer's sentence, with the schedule
    paused - the same as it would from the sweep.
    """
    schedule = _get(db, current_user.tenant_id, schedule_id)
    if schedule.status == ENDED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This schedule has ended. Start a new one rather than running it again.",
        )

    outcome = recurring_invoices.run_schedule(db, schedule, actor_id=current_user.id)
    if outcome.status == "failed":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=outcome.detail)

    db.refresh(schedule)
    return _detail(db, schedule, clock.today())
