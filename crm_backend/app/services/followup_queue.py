"""
The follow-up queue: who is waiting on us, computed from the inbox.

Nothing here is typed in by hand and no model is involved. Each row is a
statement about data that already exists, and every row carries the sentence
that says why it is there, so a person can disagree with the reason rather than
with a score.

Three lists, each one a question:

- **Needs a reply today**: the customer's message is the last one in the thread
  and it has been sitting longer than REPLY_AFTER_HOURS.
- **Waiting on them**: our message is the last one and nothing has come back in
  WAITING_AFTER_DAYS.
- **Owes money**: an issued invoice past its due date, for the contact the
  thread belongs to.

The order is fixed and explainable: needs-a-reply first, then money, then
waiting, and within a list the oldest first. A dismissed row is hidden until
its dismissal expires; the data behind it is never touched.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.phones import normalise_phone

from app.models.chat import ChatMessage, Conversation
from app.models.crm import Contact
from app.core.invoice_status import OWED_STATUSES
from app.services.money import credits_by_invoice
from app.models.finance import Invoice, Payment

#: How long a customer's message may sit before the row appears.
REPLY_AFTER_HOURS = 4
#: How long after our last message we count the thread as waiting on them.
WAITING_AFTER_DAYS = 3

KIND_NEEDS_REPLY = "needs_reply"
KIND_OWES_MONEY = "owes_money"
KIND_WAITING = "waiting"

KIND_ORDER = {KIND_NEEDS_REPLY: 0, KIND_OWES_MONEY: 1, KIND_WAITING: 2}

KIND_TITLES = {
    KIND_NEEDS_REPLY: "Needs a reply today",
    KIND_OWES_MONEY: "Owes money",
    KIND_WAITING: "Waiting on them",
}


@dataclass
class QueueRow:
    kind: str
    conversation_id: int
    customer_number: str
    contact_id: Optional[int]
    contact_name: Optional[str]
    last_message_at: datetime
    reason: str
    invoice_id: Optional[int] = None
    amount_due: Optional[Decimal] = None

    def as_dict(self) -> Dict:
        """The row in the shape the queue screen draws."""
        return {
            "kind": self.kind,
            "conversation_id": self.conversation_id,
            "customer_number": self.customer_number,
            "contact_id": self.contact_id,
            "contact_name": self.contact_name,
            "last_message_at": self.last_message_at.isoformat() if self.last_message_at else None,
            "reason": self.reason,
            "invoice_id": self.invoice_id,
            "amount_due": str(self.amount_due) if self.amount_due is not None else None,
        }


def _days(seconds: float) -> str:
    days = int(seconds // 86400)
    if days >= 1:
        return f"{days} day{'s' if days != 1 else ''}"
    hours = max(1, int(seconds // 3600))
    return f"{hours} hour{'s' if hours != 1 else ''}"


def _phone_key(value: Optional[str]) -> str:
    """
    One spelling, so every way of writing the number is the same person.

    This stripped everything but the digits, which made "+91 90000 00001" and
    "919000000001" agree but left "09000000001" - the same mobile with the trunk
    zero still on it - as a different customer. The canonical form knows about
    trunk zeros, so it is the one used everywhere.
    """
    return normalise_phone(value) or ""


def _last_message(db: Session, tenant_id: int, conversation_id: int) -> Optional[ChatMessage]:
    return (
        db.query(ChatMessage)
        .filter(
            ChatMessage.tenant_id == tenant_id,
            ChatMessage.conversation_id == conversation_id,
        )
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .first()
    )


def _unpaid_invoices(db: Session, tenant_id: int, contact_ids: List[int], now: datetime):
    """
    Issued invoices past due, with what is still owed on each.

    Paid amounts are summed per invoice rather than trusted from a status
    column: a payment recorded without the status moving is a real thing, and
    the queue must not chase money that has already arrived.
    """
    if not contact_ids:
        return {}
    paid = (
        db.query(Payment.invoice_id.label("invoice_id"), func.sum(Payment.amount).label("paid"))
        .filter(Payment.tenant_id == tenant_id)
        .group_by(Payment.invoice_id)
        .subquery()
    )
    rows = (
        db.query(Invoice, func.coalesce(paid.c.paid, 0))
        .outerjoin(paid, paid.c.invoice_id == Invoice.id)
        .filter(
            Invoice.tenant_id == tenant_id,
            Invoice.contact_id.in_(contact_ids),
            Invoice.due_date.isnot(None),
            Invoice.due_date < now,
            Invoice.status.in_(OWED_STATUSES),
            Invoice.cancelled_at.is_(None),
        )
        .all()
    )
    # A credited invoice is not owed at its full total, and a queue that chases
    # it anyway asks a customer for money they no longer owe.
    credited = credits_by_invoice(db, tenant_id)
    by_contact: Dict[int, tuple] = {}
    for invoice, paid_amount in rows:
        outstanding = (
            Decimal(str(invoice.total_amount or 0))
            - Decimal(str(paid_amount or 0))
            - credited.get(invoice.id, Decimal("0"))
        )
        if outstanding <= 0:
            continue
        current = by_contact.get(invoice.contact_id)
        if current is None or invoice.due_date < current[0].due_date:
            by_contact[invoice.contact_id] = (invoice, outstanding)
    return by_contact


def build(
    db: Session,
    tenant_id: int,
    now: Optional[datetime] = None,
    include_money: bool = True,
) -> Dict[str, List[QueueRow]]:
    """
    The three lists, newest data, computed on every call.

    ``now`` is a parameter so a test can stand at a fixed moment instead of
    waiting for a clock.

    ``include_money`` is false for a caller who may not read the ledger: the
    owes-money list is an invoice and a balance, so it is left out entirely
    rather than shown with the figures blanked, and the caller never receives a
    list it cannot answer.
    """
    now = now or datetime.now(timezone.utc)

    conversations = (
        db.query(Conversation).filter(Conversation.tenant_id == tenant_id).all()
    )

    contacts = {
        _phone_key(contact.phone): contact
        for contact in db.query(Contact)
        .filter(Contact.tenant_id == tenant_id, Contact.deleted_at.is_(None))
        .all()
    }

    lists: Dict[str, List[QueueRow]] = {
        KIND_NEEDS_REPLY: [],
        KIND_WAITING: [],
    }
    if include_money:
        lists[KIND_OWES_MONEY] = []

    for conversation in conversations:
        # A thread with no customer number is not a conversation anybody can be
        # chased in, and it cannot be matched to a contact or an invoice.
        if not _phone_key(conversation.customer_number):
            continue
        last = _last_message(db, tenant_id, conversation.id)
        if last is None:
            continue
        contact = contacts.get(_phone_key(conversation.customer_number))
        age = (now - last.created_at).total_seconds()
        inbound = _phone_key(last.from_number) == _phone_key(conversation.customer_number)

        if inbound and age >= REPLY_AFTER_HOURS * 3600:
            lists[KIND_NEEDS_REPLY].append(
                QueueRow(
                    kind=KIND_NEEDS_REPLY,
                    conversation_id=conversation.id,
                    customer_number=conversation.customer_number,
                    contact_id=contact.id if contact else None,
                    contact_name=contact.name if contact else None,
                    last_message_at=last.created_at,
                    reason=f"Their last message has been unanswered for {_days(age)}.",
                )
            )
        elif not inbound and age >= WAITING_AFTER_DAYS * 86400:
            lists[KIND_WAITING].append(
                QueueRow(
                    kind=KIND_WAITING,
                    conversation_id=conversation.id,
                    customer_number=conversation.customer_number,
                    contact_id=contact.id if contact else None,
                    contact_name=contact.name if contact else None,
                    last_message_at=last.created_at,
                    reason=f"We last wrote {_days(age)} ago and nothing has come back.",
                )
            )

    if not include_money:
        for rows in lists.values():
            rows.sort(key=lambda row: (KIND_ORDER[row.kind], row.last_message_at))
        return lists

    contact_ids = [c.id for c in contacts.values()]
    overdue = _unpaid_invoices(db, tenant_id, contact_ids, now)
    for conversation in conversations:
        contact = contacts.get(_phone_key(conversation.customer_number))
        if contact is None or contact.id not in overdue:
            continue
        invoice, outstanding = overdue[contact.id]
        last = _last_message(db, tenant_id, conversation.id)
        lists[KIND_OWES_MONEY].append(
            QueueRow(
                kind=KIND_OWES_MONEY,
                conversation_id=conversation.id,
                customer_number=conversation.customer_number,
                contact_id=contact.id,
                contact_name=contact.name,
                last_message_at=last.created_at if last else invoice.due_date,
                reason=(
                    f"Invoice {invoice.invoice_number or invoice.id} was due "
                    f"{_days((now - invoice.due_date).total_seconds())} ago and "
                    f"{outstanding} {invoice.currency or ''}".rstrip() + " is unpaid."
                ),
                invoice_id=invoice.id,
                amount_due=outstanding,
            )
        )

    for rows in lists.values():
        rows.sort(key=lambda row: (KIND_ORDER[row.kind], row.last_message_at))
    return lists


def counts(lists: Dict[str, List[QueueRow]]) -> Dict[str, int]:
    """How many rows are in each list, under the list's own name."""
    return {kind: len(rows) for kind, rows in lists.items()}
