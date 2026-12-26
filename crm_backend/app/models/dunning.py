# app/models/dunning.py
"""
Chasing a bill, as rows rather than as a flag on the invoice.

The same reasoning as the consent log: "we reminded them twice" has to be a
statement with a date and an address behind it, because it is the thing a
workspace points at when a customer says nobody told them. So every reminder is
a row, and the row is written before the message leaves.

Two columns carry the rules rather than the code:

- ``step`` is which point in the cadence this was, and ``due_on`` is the invoice
  due date it was computed from. Together they are unique, so a retried sweep or
  a beat that fires twice cannot send the same reminder twice, and an invoice
  whose due date moves starts a fresh cadence instead of continuing the old one.
- ``status`` says what happened: claimed, sent, failed, or skipped with the
  reason. A skipped row is not noise; it is how the screen answers "why did this
  customer never get a reminder".
- ``claimed_at`` and ``sent_at`` are what make "written before the message leaves"
  true rather than aspirational. A row that is still ``claimed`` with no
  ``sent_at`` is a send that was interrupted: it is not retried by the sweep,
  because a customer must not get the same demand twice, and it is retried once by
  the reaper in ``app/services/dunning.py`` after a window longer than any send
  takes. At most once, with a way back from the crash, instead of choosing which
  failure to live with.
"""

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database import Base

CLAIMED = "claimed"
SENT = "sent"
FAILED = "failed"
SKIPPED = "skipped"

STATUSES = (CLAIMED, SENT, FAILED, SKIPPED)


class InvoiceReminder(Base):
    """One attempt to remind a customer about one invoice."""

    __tablename__ = "invoice_reminders"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False)
    contact_id = Column(Integer, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False)

    #: Which point in the cadence: 0 is the reminder before the due date.
    step = Column(Integer, nullable=False)
    #: The invoice due date this step was computed from.
    due_on = Column(Date, nullable=False)

    channel = Column(String(16), nullable=False, server_default="email")
    status = Column(String(16), nullable=False)
    #: Why it was skipped, or what failed. Null on a sent reminder.
    reason = Column(Text, nullable=True)
    to_email = Column(String(320), nullable=True)

    #: When this row claimed the step, before anything left the building. A claim
    #: is the only thing that stops a second copy going out, so it is written first.
    claimed_at = Column(DateTime(timezone=True), nullable=True)
    #: When the message actually left. Null on a claim, a failure, or a skip.
    sent_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(
            f"status IN ('{CLAIMED}', '{SENT}', '{FAILED}', '{SKIPPED}')",
            name="ck_invoice_reminders_status",
        ),
        UniqueConstraint(
            "invoice_id", "step", "due_on", name="uq_invoice_reminders_invoice_step_due"
        ),
        Index("ix_invoice_reminders_tenant_created", "tenant_id", "created_at"),
    )
