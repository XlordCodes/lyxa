# app/services/recurring_invoices.py
"""
Billing somebody on a schedule, and being honest about the months that fail.

What this owns, and the decision behind each one:

- **One invoice per date, ever.** The run table's unique key on (schedule, date)
  is the guard, so a retried sweep is a no-op rather than a second invoice for the
  same month. That is the failure that costs a customer relationship, which is why
  the guard is claimed *before* the invoice is written and committed with it: a
  guard that is recorded after the invoice only stops a second attempt that
  survives to write its own record, and the attempt that died is exactly the one
  that will be retried.
- **The issuer issues.** Every run calls ``invoice_issue.issue`` with the
  schedule's current lines, so the serial, the place of supply, the GST split and
  the ledger are the invoice path's own. A schedule cannot produce an invoice that
  behaves differently from a hand-written one.
- **A refused run pauses the schedule and says why.** The refusal is in the
  issuer's words ("no state on their address"), it is written on the schedule and
  on the run, and the schedule stops instead of retrying the same refusal every
  morning. The date stays where it was, so resuming after the fix issues that
  month rather than skipping it.
- **A missed date is recorded as skipped, not invented.** A schedule that has not
  run for four months issues once, for the date it owed, and the dates it moved
  past are written as skipped with the reason. Back-billing four invoices at once
  is not something software should decide to do.
- **Editing the lines changes the next invoice only.** The lines are copied into
  the invoice at issue time, so what a customer already received cannot change
  under them.
"""

import calendar
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice
from app.models.recurring import (
    ACTIVE,
    ENDED,
    FAILED,
    ISSUED,
    PAUSED,
    SKIPPED,
    InvoiceSchedule,
    InvoiceScheduleRun,
)
from app.core import clock
from app.services import invoice_issue
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)


#: What a run row says while its attempt is still in flight. It is overwritten with
#: the outcome before the commit, so nobody reads it except after a crash.
STOPPED = "The sweep stopped before this date finished."


@dataclass
class Outcome:
    """What happened to one schedule in this run."""

    schedule_id: int
    run_on: date
    status: str
    invoice_id: Optional[int] = None
    detail: str = ""


def advance(day: date, frequency: str, count: int) -> date:
    """
    The next date on the cadence, from a date that may be in the past.

    Months are the awkward one: the 31st plus a month is not the 31st of a month
    that has 30 days. Clamping to the last day of the target month keeps the
    intent ("the end of the month") instead of rolling into the next one.
    """
    if frequency == "weekly":
        return day + timedelta(weeks=count)

    months = {"monthly": 1, "quarterly": 3, "yearly": 12}[frequency] * count
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def due_schedules(db: Session, tenant_id: int, today: date) -> List[InvoiceSchedule]:
    """The schedules that owe an invoice today."""
    return (
        db.query(InvoiceSchedule)
        .filter(
            InvoiceSchedule.tenant_id == tenant_id,
            InvoiceSchedule.status == ACTIVE,
            InvoiceSchedule.next_run_on <= today,
        )
        .order_by(InvoiceSchedule.next_run_on, InvoiceSchedule.id)
        .all()
    )


def _lines(schedule: InvoiceSchedule) -> List[invoice_issue.IssueLine]:
    return [
        invoice_issue.IssueLine(
            description=item.description,
            quantity=Decimal(str(item.quantity)),
            unit_price=Decimal(str(item.unit_price)),
            hsn_sac=item.hsn_sac,
            unit=item.unit,
            tax_rate_bp=item.tax_rate_bp or 0,
        )
        for item in schedule.items
    ]


def _record(
    db: Session,
    schedule: InvoiceSchedule,
    run_on: date,
    status: str,
    *,
    invoice_id: Optional[int] = None,
    detail: Optional[str] = None,
) -> Optional[InvoiceScheduleRun]:
    """
    Write one run, tolerating the unique key.

    Two sweeps racing on the same schedule is not an error worth raising: the
    second one loses the insert and reports nothing, which is what "one invoice
    per date" means.
    """
    row = InvoiceScheduleRun(
        tenant_id=schedule.tenant_id,
        schedule_id=schedule.id,
        run_on=run_on,
        status=status,
        invoice_id=invoice_id,
        detail=detail,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    db.refresh(row)
    return row


def _reserve(
    db: Session, schedule: InvoiceSchedule, run_on: date
) -> Optional[InvoiceScheduleRun]:
    """
    Claim this date before writing anything else, and do not commit it.

    The row goes in flushed but uncommitted, so the unique key answers now - before
    an invoice exists - and the invoice, the row and the schedule's new date reach
    the database in one commit. Two consequences, both the point:

    - a second sweep racing on the same date blocks on the unique key and loses,
      before it has written an invoice to lose with;
    - a sweep that dies mid-way leaves nothing at all, so the next one issues the
      date rather than finding a half-finished run it must guess about.

    The placeholder status never escapes this transaction: it is overwritten with
    the outcome before the commit. It says "failed" because the table's vocabulary
    is issued/failed/skipped and a run that stops before it finishes did fail; the
    sentence is what tells an operator it stopped rather than was refused.
    """
    schedule_id, tenant_id = schedule.id, schedule.tenant_id
    row = InvoiceScheduleRun(
        tenant_id=tenant_id,
        schedule_id=schedule_id,
        run_on=run_on,
        status=FAILED,
        detail=STOPPED,
    )
    db.add(row)
    try:
        db.flush()
        return row
    except IntegrityError:
        db.rollback()

    existing = (
        db.query(InvoiceScheduleRun)
        .filter(
            InvoiceScheduleRun.schedule_id == schedule_id,
            InvoiceScheduleRun.run_on == run_on,
        )
        .first()
    )
    if existing is None:
        # The conflicting row is not there to read, which the unique key does not
        # allow - unless the other transaction rolled back and took its row with
        # it. Nothing was issued in this attempt; the next sweep asks again.
        return None
    if existing.status == ISSUED:
        # This date has an invoice. That is the whole guard, and it answers here,
        # before this attempt has written anything.
        return None

    # A date that was refused, or a run that stopped, has no invoice - which is
    # why the docstring's promise is that resuming after the fix issues that month
    # rather than skipping it. The row is the record of the attempt, not a
    # reservation against ever trying again, so this attempt takes it over.
    existing.status = FAILED
    existing.invoice_id = None
    existing.detail = STOPPED
    db.flush()
    return existing


def _email_invoice(db: Session, schedule: InvoiceSchedule, invoice: Invoice) -> Optional[str]:
    """
    Email the invoice, and say what went wrong if it could not.

    Not raising: the invoice exists and the schedule did its job. A mail failure
    is recorded on the run so somebody sees it, and the invoice is still there to
    send by hand.
    """
    from app.services import invoice_email

    contact = db.query(Contact).filter(Contact.id == schedule.contact_id).first()
    to_email = (contact.email or "").strip() if contact else ""
    if not to_email:
        return "The customer has no email address, so the invoice was not emailed."
    try:
        invoice_email.send(
            db, tenant_id=schedule.tenant_id, invoice_id=invoice.id, to_email=to_email
        )
    except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
        logger.warning(
            "recurring invoice email failed",
            extra={"schedule_id": schedule.id, "invoice_id": invoice.id, "error": str(exc)},
        )
        return f"The invoice was issued but not emailed: {exc}"
    return None


def run_schedule(
    db: Session,
    schedule: InvoiceSchedule,
    *,
    today: Optional[date] = None,
    actor_id: Optional[int] = None,
) -> Outcome:
    """
    Issue what this schedule owes today, once.

    Shared by the sweep and by "run it now", so the button and the clock cannot
    behave differently.
    """
    today = today or clock.today()
    run_on = schedule.next_run_on

    if schedule.end_on and run_on > schedule.end_on:
        schedule.status = ENDED
        db.commit()
        return Outcome(schedule.id, run_on, SKIPPED, detail="The schedule ended before this date.")

    lines = _lines(schedule)
    if not lines:
        # Nothing to bill. Recorded rather than raised, because a schedule with no
        # lines is a workspace mistake that has to be visible, not a crash.
        detail = "This schedule has no lines, so there was nothing to invoice."
        row = _record(db, schedule, run_on, FAILED, detail=detail)
        schedule.last_error = detail
        schedule.status = PAUSED
        db.commit()
        return Outcome(schedule.id, run_on, FAILED, detail=detail) if row else Outcome(
            schedule.id, run_on, SKIPPED, detail="Already recorded."
        )

    # Claim the date before the invoice exists. See _reserve: the unique key is the
    # only thing standing between a retried or a racing sweep and a second invoice
    # for one month, and it can only stop the invoice if it is asked first.
    run_row = _reserve(db, schedule, run_on)
    if run_row is None:
        return Outcome(schedule.id, run_on, SKIPPED, detail="Already recorded.")

    due = None
    if schedule.due_in_days:
        due = datetime.combine(
            run_on + timedelta(days=schedule.due_in_days), datetime.min.time()
        ).replace(tzinfo=timezone.utc)

    try:
        # commit=False: the invoice, this run's row and the schedule's new date are
        # one commit. The issuer has to serialise the invoice before it is written
        # - the serial is on it - so it commits for itself by default, and a caller
        # that has a record to write alongside it is what this argument is for.
        invoice = invoice_issue.issue(
            db,
            schedule.tenant_id,
            schedule.contact_id,
            lines,
            actor_id=actor_id or schedule.created_by,
            due_date=due,
            commit=False,
        )
    except invoice_issue.IssueRefused as exc:
        detail = str(exc)
        run_row.status = FAILED
        run_row.detail = detail
        schedule.last_error = detail
        schedule.status = PAUSED
        schedule.last_run_at = datetime.now(timezone.utc)
        AuditService(db).log_event(
            actor_id=actor_id,
            entity="InvoiceSchedule",
            entity_id=schedule.id,
            action="run_refused",
            changes={"reason": {"old": None, "new": detail}},
            tenant_id=schedule.tenant_id,
        )
        db.commit()
        return Outcome(schedule.id, run_on, FAILED, detail=detail)

    # The invoice is written but not yet committed. Say so on the run row now, so
    # that a commit happening inside the email send records the truth.
    run_row.status = ISSUED
    run_row.invoice_id = invoice.id
    db.flush()

    email_error = None
    if schedule.send_email:
        email_error = _email_invoice(db, schedule, invoice)
    run_row.detail = email_error

    next_run = advance(run_on, schedule.frequency, schedule.interval_count)
    schedule.next_run_on = next_run
    schedule.last_run_at = datetime.now(timezone.utc)
    schedule.last_invoice_id = invoice.id
    schedule.last_error = None
    if schedule.end_on and next_run > schedule.end_on:
        schedule.status = ENDED
    # The row goes in with the invoice it names, in one commit: written after
    # the commit it was inserted and rolled back, so a schedule that issued an
    # invoice left no record of having done it.
    AuditService(db).log_event(
        actor_id=actor_id,
        entity="InvoiceSchedule",
        entity_id=schedule.id,
        action="invoice_issued",
        changes={"invoice_id": {"old": None, "new": invoice.id}},
        tenant_id=schedule.tenant_id,
    )
    db.commit()

    # Every date this schedule moved past is written down as skipped, so a gap in
    # the history explains itself instead of looking like missing data. Written
    # after the commit above on purpose: the invoice, its run row and the schedule's
    # new date are the facts that must not disagree, and each of these rows commits
    # on its own. A crash between them costs a line of history, not a customer.
    while next_run <= today:
        _record(
            db,
            schedule,
            next_run,
            SKIPPED,
            detail="The cadence had already moved past this date when the schedule ran.",
        )
        next_run = advance(next_run, schedule.frequency, schedule.interval_count)

    # The commit above moved the schedule one step on; the loop may have walked it
    # several, and next_run_on has to say where it will really run next or the
    # schedule comes due again on a date it already recorded.
    if schedule.next_run_on != next_run:
        schedule.next_run_on = next_run
        db.commit()

    return Outcome(schedule.id, run_on, ISSUED, invoice_id=invoice.id, detail=email_error or "")


def run(
    db: Session,
    tenant_id: int,
    *,
    today: Optional[date] = None,
    actor_id: Optional[int] = None,
) -> List[Outcome]:
    """Every schedule in one workspace that owes an invoice today."""
    today = today or clock.today()
    outcomes: List[Outcome] = []
    for schedule in due_schedules(db, tenant_id, today):
        # Read before the try: a rollback expires the instance, and the outcome
        # has to name the date the schedule was working on.
        schedule_id, run_on = schedule.id, schedule.next_run_on
        try:
            outcomes.append(run_schedule(db, schedule, today=today, actor_id=actor_id))
        except Exception:  # noqa: BLE001 - one schedule must not stop the rest
            logger.exception("recurring invoice failed for schedule %s", schedule_id)
            db.rollback()
            # Counted, not only logged. These outcomes are what the nightly sweep
            # adds up, and a schedule that threw reported as "failed: 0" says the
            # workspace was billed when nobody was. The exception's own words stay
            # in the log: they are ours, and a workspace has no use for them.
            outcomes.append(
                Outcome(
                    schedule_id,
                    run_on,
                    FAILED,
                    detail=(
                        "This schedule could not be run. Nothing was charged for it, "
                        "and the next run will try the same date again."
                    ),
                )
            )
    return outcomes


def workspaces_with_schedules(db: Session) -> List[int]:
    """Every workspace with a schedule that is running."""
    rows = (
        db.query(InvoiceSchedule.tenant_id)
        .filter(InvoiceSchedule.status == ACTIVE)
        .distinct()
        .all()
    )
    return [row[0] for row in rows]
