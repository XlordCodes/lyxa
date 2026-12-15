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
- **Stop on paid, cancelled, or withdrawn consent.** Money already in is not
  chased, a voided document is not sent as if it were owed, and somebody who
  unsubscribed is left alone even though a bill is not a newsletter: a person can
  still send that one by hand, and cannot un-send software's fifth email.
- **A due date that moves starts again.** The step is tied to the due date it was
  computed from, so a customer who gets an extension is not chased for the old
  date.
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
from app.models.dunning import FAILED, SENT, SKIPPED, InvoiceReminder
from app.models.finance import Invoice, Payment
from app.models.tenant import Tenant
from app.services.consent_service import ConsentService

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
    """What is still owed, from the payments themselves rather than the status."""
    paid = (
        db.query(func.coalesce(func.sum(Payment.amount), 0))
        .filter(Payment.tenant_id == tenant_id, Payment.invoice_id == invoice.id)
        .scalar()
    )
    return Decimal(str(invoice.total_amount or 0)) - Decimal(str(paid or 0))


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
            Invoice.status.in_(("issued", "sent", "overdue")),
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
        if unsubscribed(db, tenant_id, contact.id):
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
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    db.refresh(row)
    return row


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
    outcomes: List[Outcome] = []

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

        try:
            sender(db, tenant_id, item)
        except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
            logger.warning(
                "invoice reminder failed", extra={"invoice_id": item.invoice.id, "error": str(exc)}
            )
            row = _write(
                db,
                tenant_id,
                item.invoice,
                item.step,
                item.due_on,
                FAILED,
                reason=str(exc),
                to_email=item.to_email,
            )
            if row is not None:
                outcomes.append(Outcome(item.invoice.id, item.step, FAILED, str(exc)))
            continue

        row = _write(
            db,
            tenant_id,
            item.invoice,
            item.step,
            item.due_on,
            SENT,
            to_email=item.to_email,
        )
        if row is not None:
            outcomes.append(Outcome(item.invoice.id, item.step, SENT))

    return outcomes


def workspaces_with_dunning(db: Session) -> List[int]:
    """Every workspace that has switched this on."""
    rows = db.query(Tenant.id).filter(Tenant.dunning_enabled.is_(True)).all()
    return [row[0] for row in rows]


def unsubscribed(db: Session, tenant_id: int, contact_id: int) -> bool:
    """
    Whether this customer has told the workspace to stop emailing them.

    A billing reminder is not a newsletter, and a workspace could argue it should
    still arrive. It does not: the software stops, and a person can send the one
    email that matters by hand. Sending a fifth automated email to somebody who
    asked for none is how a workspace loses the customer and its sending domain.
    """
    from app.models.consent import REVOKED

    service = ConsentService(db)
    return service.status(tenant_id, contact_id, "email", "marketing") == REVOKED
