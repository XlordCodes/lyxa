# app/services/dunning.py
"""
Chasing an unpaid invoice, in a shape a small business would recognise.

What it does: for every invoice that is issued, not paid, not cancelled, and past
one of the points in the cadence, it prepares one email about that one invoice.
Nothing here sends anything on its own - ``plan`` says what would go out and
``run`` sends it - so the screen can show the same list the sender would work
from, and a test can read it without a mailbox.

Five decisions, each one the answer to something that goes wrong in real
collections:

- **One invoice per message.** An AP clerk who receives a statement with four
  invoices has to research it; one invoice with one amount and one date can be
  paid from the email. This is the single most important thing the cadence does.
- **Only the newest step that has come due.** A workspace that turns this on for
  the first time has invoices ninety days old. Sending them the day-30 email and
  then the day-14 one is a backlog, not a cadence, so older steps are recorded as
  skipped with the reason.
- **Stop on paid or cancelled, not on a marketing opt-out.** Money already in is
  not chased, and a voided document is not sent as if it were owed. A marketing
  unsubscribe does not stop a bill: an invoice is transactional, the same way the
  products this is compared against treat it, and a customer who asked for no
  newsletters has not asked to be let off paying. The way out of the ladder is
  stopping the chase on that one invoice by hand, which is audited. What keeps
  the ladder from being a way round the opt-out is that it can only send the
  bill: the words come from this module, never from a caller, and the template is
  `invoice_reminder` and nothing else.
- **A due date that moves starts again.** The step is tied to the due date it was
  computed from, so a customer who gets an extension is not chased for the old
  date.
- **It ends with a person.** At the last step the sweep writes a task for
  somebody in the workspace - the invoice number, the customer and the amount in
  the title - so the fifth letter is not the last thing that happens to an
  invoice that is a month overdue.
- **Once per step, ever.** The unique key on (invoice, step, due date) is what
  makes a retried sweep a no-op rather than a second email.
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.dunning import CLAIMED, FAILED, SENT, SKIPPED, InvoiceReminder
from app.core.invoice_status import OWED_STATUSES
from app.services.money import invoice_outstanding
from app.models.finance import Invoice, Payment
from app.models.task import Task
from app.models.tenant import Tenant

logger = logging.getLogger(__name__)

#: Days from the due date at which a reminder goes. Negative is before it.
#:
#: Short on purpose. The published B2B cadences run to day 60 in seven touches,
#: and they are written for accounts-payable departments that pay on a cycle. This
#: product's customers are small businesses whose buyer is the person who answers
#: the phone, so the fifth email is worth less than a call, and the cadence ends
#: with a task for a person rather than with a sterner email.
CADENCE = (-3, 1, 7, 14, 30)

#: How long after its own date a step may still go out. Past this the cadence has
#: moved on, and a backlog is skipped rather than delivered late.
GRACE_DAYS = 7

CHANNEL = "email"

#: How long a claimed reminder may sit with nothing sent before the reaper treats it
#: as a run that died. Long on purpose: an SMTP send is seconds, so fifteen minutes
#: cannot race a send that is genuinely in flight, and the cost of being wrong in
#: this direction is a reminder that goes out a quarter of an hour late.
#:
#: The alternative - no window at all - is a step that is skipped for ever, and the
#: window is what lets the crash case be recovered instead of lived with.
SEND_WINDOW = timedelta(minutes=15)


@dataclass
class Planned:
    """One reminder that would go out, before anything is sent."""

    invoice: Invoice
    contact: Contact
    step: int
    due_on: date
    to_email: str
    outstanding: Decimal
    days_from_due: int


@dataclass
class Outcome:
    """What happened to one invoice in this run."""

    invoice_id: int
    step: int
    status: str
    detail: str = ""


def _outstanding(db: Session, tenant_id: int, invoice: Invoice) -> Decimal:
    """What is still owed, from the rows themselves rather than the status.

    The arithmetic lives in app/services/money.py: a credited invoice is owed
    less than an unpaid one, and this used to subtract payments only, so a
    customer who had been credited would have been chased for money they no
    longer owed.
    """
    return invoice_outstanding(invoice)


def _steps_taken(db: Session, invoice: Invoice, due_on: date) -> set:
    rows = (
        db.query(InvoiceReminder.step)
        .filter(
            InvoiceReminder.invoice_id == invoice.id,
            InvoiceReminder.due_on == due_on,
        )
        .all()
    )
    return {row[0] for row in rows}


def _newest_due_step(due_on: date, now: datetime) -> Optional[tuple]:
    """
    The newest step whose date has arrived, with how long ago it arrived.

    Newest rather than oldest: an invoice that is twenty days late is due the
    day-14 reminder, not the day-1 one it never got.
    """
    best = None
    for index, offset in enumerate(CADENCE):
        arrives = due_on + timedelta(days=offset)
        if arrives <= now.date():
            best = (index, offset, (now.date() - arrives).days)
    return best


def plan(
    db: Session, tenant_id: int, now: Optional[datetime] = None
) -> List[Planned]:
    """What would go out for this workspace right now. Sends nothing."""
    now = now or datetime.now(timezone.utc)

    invoices = (
        db.query(Invoice)
        .filter(
            Invoice.tenant_id == tenant_id,
            Invoice.status.in_(OWED_STATUSES),
            Invoice.cancelled_at.is_(None),
            Invoice.chase_stopped_at.is_(None),
            Invoice.due_date.isnot(None),
        )
        .all()
    )
    if not invoices:
        return []

    contacts = {
        contact.id: contact
        for contact in db.query(Contact)
        .filter(Contact.id.in_({invoice.contact_id for invoice in invoices}))
        .all()
    }

    planned: List[Planned] = []
    for invoice in invoices:
        contact = contacts.get(invoice.contact_id)
        if contact is None:
            continue
        email = (contact.email or "").strip()
        if not email:
            continue
        if _outstanding(db, tenant_id, invoice) <= 0:
            continue

        due_on = invoice.due_date.date()
        newest = _newest_due_step(due_on, now)
        if newest is None:
            continue
        index, offset, late_by = newest
        if late_by > GRACE_DAYS:
            continue
        if index in _steps_taken(db, invoice, due_on):
            continue

        planned.append(
            Planned(
                invoice=invoice,
                contact=contact,
                step=index,
                due_on=due_on,
                to_email=email,
                outstanding=_outstanding(db, tenant_id, invoice),
                days_from_due=offset,
            )
        )
    return planned


#: The last step in the cadence. When it goes out, the invoice stops being
#: something a machine chases and becomes something a person has to deal with.
LAST_STEP = len(CADENCE) - 1


def _task_owner(db: Session, tenant_id: int, invoice: Invoice, contact: Contact) -> Optional[int]:
    """
    Who the task belongs to.

    A task nobody owns is a task nobody does, so this always names somebody: the
    person who owns the customer, and failing that the workspace's first admin.
    The owner is who knows the job; the admin is who exists.
    """
    # An invoice carries no author column of its own - the issuer writes it into
    # the audit trail - so the chain starts at the person who owns the customer.
    for candidate in (contact.owner_id,):
        if candidate:
            return candidate

    from app.models.auth import User

    row = (
        db.query(User.id)
        .filter(User.tenant_id == tenant_id)
        .order_by(User.id)
        .first()
    )
    return row[0] if row else None


def _task_for_last_step(
    db: Session, tenant_id: int, invoice: Invoice, contact: Contact, outstanding: Decimal
) -> Optional[Task]:
    """
    The task that ends the cadence: one overdue invoice, for one person to deal with.

    The title names the invoice and the customer because there is no invoice link
    on a task yet - inventing a column for it here would be a schema change
    dressed up as a feature. The contact link is real, so the task also points at
    the person it is about.
    """
    owner_id = _task_owner(db, tenant_id, invoice, contact)
    if owner_id is None:
        logger.warning(
            "no task owner for an overdue invoice", extra={"invoice_id": invoice.id}
        )
        return None

    number = invoice.invoice_number or f"#{invoice.id}"
    amount = f"{invoice.currency or ''} {outstanding:,.2f}".strip()
    title = f"Overdue: invoice {number} for {contact.name} ({amount})"[:200]

    task = Task(
        tenant_id=tenant_id,
        owner_id=owner_id,
        created_by=None,
        title=title,
        notes=(
            f"Reminders have run their course on invoice {number}. "
            "Decide what to do next: call the customer, agree a date, or stop the chase."
        ),
        due_at=datetime.now(timezone.utc),
        status="open",
        contact_id=contact.id,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def _claim(
    db: Session,
    invoice: Invoice,
    step: int,
    due_on: date,
    to_email: str,
    now: datetime,
) -> Optional[InvoiceReminder]:
    """
    Take this step before sending it, and say so in the database.

    The insert is the only thing standing between a customer and the same demand
    twice, so it happens before the send and it is committed before the send. The
    unique key on (invoice, step, due date) answers here; a second sweep, a beat
    that fires twice, or a reaper and a sweep meeting on the same row all lose
    here, with nothing sent.
    """
    row = InvoiceReminder(
        tenant_id=invoice.tenant_id,
        invoice_id=invoice.id,
        contact_id=invoice.contact_id,
        step=step,
        due_on=due_on,
        channel=CHANNEL,
        status=CLAIMED,
        to_email=to_email,
        claimed_at=now,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    db.refresh(row)
    return row


def _write(
    db: Session,
    tenant_id: int,
    invoice: Invoice,
    step: int,
    due_on: date,
    status: str,
    *,
    reason: Optional[str] = None,
    to_email: Optional[str] = None,
) -> Optional[InvoiceReminder]:
    """
    Record one attempt, tolerating the unique key.

    Two sweeps racing on the same invoice is not an error worth raising: the
    second one loses the insert and reports nothing, which is exactly what
    "once per step" means.
    """
    row = InvoiceReminder(
        tenant_id=tenant_id,
        invoice_id=invoice.id,
        contact_id=invoice.contact_id,
        step=step,
        due_on=due_on,
        channel=CHANNEL,
        status=status,
        reason=reason,
        to_email=to_email,
        sent_at=datetime.now(timezone.utc) if status == SENT else None,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    db.refresh(row)
    return row


def reap(
    db: Session,
    tenant_id: int,
    now: Optional[datetime] = None,
    *,
    send=None,
    window: timedelta = SEND_WINDOW,
) -> List[Outcome]:
    """
    Finish the reminders a run that died left claimed, once, and only the old ones.

    A claim means a send was started. If it is still a claim ``window`` later, the
    run that made it is gone - nothing else in this module holds a claim open for
    longer than a send takes - so this sends it, once, and records it. That is the
    way back from the crash: the alternative, a claim nobody touches, is a step
    that is skipped for ever, and the customer never hears about the invoice.

    What it will not do is the other half, which is the half that matters more: a
    claim made a moment ago is left alone. Reaping it would send a second copy of a
    demand that is in flight, which is exactly the duplicate this whole two-state
    record exists to prevent. The window is the separation between the two, and it
    is longer than any send.

    An invoice that no longer needs chasing - paid, cancelled, stopped by hand -
    closes the claim as skipped with the reason, because the reminder was owed when
    it was claimed and is not owed now.
    """
    from app.services.invoice_reminder_email import send_reminder

    now = now or datetime.now(timezone.utc)
    sender = send or send_reminder
    cutoff = now - window

    stale = (
        db.query(InvoiceReminder)
        .filter(
            InvoiceReminder.tenant_id == tenant_id,
            InvoiceReminder.status == CLAIMED,
            InvoiceReminder.claimed_at.isnot(None),
            InvoiceReminder.claimed_at <= cutoff,
        )
        .order_by(InvoiceReminder.id)
        .all()
    )
    outcomes: List[Outcome] = []
    for row in stale:
        invoice = db.get(Invoice, row.invoice_id)
        contact = db.get(Contact, row.contact_id) if invoice is not None else None
        outstanding = _outstanding(db, tenant_id, invoice) if invoice is not None else Decimal("0")

        why_not = None
        if invoice is None:
            why_not = "The invoice is gone, so this reminder was not sent."
        elif contact is None:
            why_not = "The customer is gone, so this reminder was not sent."
        elif (
            invoice.status not in OWED_STATUSES
            or invoice.cancelled_at is not None
            or invoice.chase_stopped_at is not None
        ):
            why_not = "This invoice is no longer being chased, so the reminder was not sent."
        elif outstanding <= 0:
            why_not = "This invoice has been paid, so the reminder was not sent."

        if why_not is not None:
            row.status = SKIPPED
            row.reason = why_not
            db.commit()
            logger.info(
                "dunning claim reaped as skipped",
                extra={
                    "invoice_id": row.invoice_id,
                    "step": row.step,
                    "claimed_at": str(row.claimed_at),
                    "window_minutes": int(window.total_seconds() // 60),
                    "why": why_not,
                },
            )
            outcomes.append(Outcome(row.invoice_id, row.step, SKIPPED, why_not))
            continue

        item = Planned(
            invoice=invoice,
            contact=contact,
            step=row.step,
            due_on=row.due_on,
            to_email=(contact.email or "").strip(),
            outstanding=outstanding,
            days_from_due=(now.date() - row.due_on).days,
        )
        try:
            sender(db, tenant_id, item)
        except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
            row.status = FAILED
            row.reason = str(exc)
            db.commit()
            logger.warning(
                "reaped reminder failed to send",
                extra={"invoice_id": row.invoice_id, "step": row.step, "error": str(exc)},
            )
            outcomes.append(Outcome(row.invoice_id, row.step, FAILED, str(exc)))
            if row.step == LAST_STEP:
                _task_for_last_step(db, tenant_id, invoice, contact, outstanding)
            continue

        claimed_at = row.claimed_at
        row.status = SENT
        row.sent_at = now
        db.commit()
        logger.info(
            "dunning claim reaped and sent",
            extra={
                "invoice_id": row.invoice_id,
                "step": row.step,
                "claimed_at": str(claimed_at),
                "window_minutes": int(window.total_seconds() // 60),
            },
        )
        outcomes.append(Outcome(row.invoice_id, row.step, SENT))
        if row.step == LAST_STEP:
            _task_for_last_step(db, tenant_id, invoice, contact, outstanding)

    return outcomes


def run(
    db: Session,
    tenant_id: int,
    now: Optional[datetime] = None,
    *,
    send=None,
) -> List[Outcome]:
    """
    Send what is due for one workspace, and record every attempt.

    ``send`` is the callable that puts a reminder in front of the customer. It is
    a parameter so a test can see the message that would have gone out without a
    mailbox, and so the workspace preview and the sender cannot drift apart.
    """
    from app.services.invoice_reminder_email import send_reminder

    now = now or datetime.now(timezone.utc)
    sender = send or send_reminder

    # A claim left behind by a run that died makes its step look taken, so nothing
    # else would ever send it. Finish those first, and only the old ones.
    outcomes: List[Outcome] = reap(db, tenant_id, now=now, send=sender)

    for item in plan(db, tenant_id, now):
        # Older steps on the same invoice are closed out rather than delivered
        # late, so the record shows the cadence moved past them.
        for index in range(item.step):
            if index in _steps_taken(db, item.invoice, item.due_on):
                continue
            _write(
                db,
                tenant_id,
                item.invoice,
                index,
                item.due_on,
                SKIPPED,
                reason="The cadence had already moved past this step.",
            )

        # Claimed before it is sent: the row that stops a second copy going out is
        # written and committed first, so a run that dies between the two leaves a
        # claim the reaper can find rather than a step nobody knows about.
        row = _claim(db, item.invoice, item.step, item.due_on, item.to_email, now)
        if row is None:
            continue

        try:
            sender(db, tenant_id, item)
        except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
            logger.warning(
                "invoice reminder failed", extra={"invoice_id": item.invoice.id, "error": str(exc)}
            )
            row.status = FAILED
            row.reason = str(exc)
            db.commit()
            outcomes.append(Outcome(item.invoice.id, item.step, FAILED, str(exc)))
            if item.step == LAST_STEP:
                # The email did not go, which is exactly when somebody has to pick
                # it up by hand.
                _task_for_last_step(db, tenant_id, item.invoice, item.contact, item.outstanding)
            continue

        row.status = SENT
        row.sent_at = now
        db.commit()
        outcomes.append(Outcome(item.invoice.id, item.step, SENT))

        # The cadence ends here, and it ends with somebody's name on it. The
        # unique row above is the guard: a retried sweep does not write it twice,
        # so it does not raise a second task either.
        if item.step == LAST_STEP:
            _task_for_last_step(db, tenant_id, item.invoice, item.contact, item.outstanding)

    return outcomes


def workspaces_with_dunning(db: Session) -> List[int]:
    """Every workspace that has switched this on."""
    rows = db.query(Tenant.id).filter(Tenant.dunning_enabled.is_(True)).all()
    return [row[0] for row in rows]
