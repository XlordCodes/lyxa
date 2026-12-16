# app/models/recurring.py
"""
A standing instruction to bill somebody, and the record of every time it ran.

Why this is a schedule and not a template invoice: a template can be edited and
nobody can tell what last month's invoice was billed from. Here the lines are
copied at the moment of issuing, so changing the schedule changes the next
invoice and never the ones already sent.

Three tables, because three different things are true:

- the schedule (``invoice_schedules``) is what somebody set up: who, how often,
  from when, and whether it is running;
- its lines (``invoice_schedule_items``) are the current price, not history;
- every run (``invoice_schedule_runs``) is a fact: a date, the invoice it issued,
  or the reason it could not. The unique key on (schedule, date) is what makes a
  retried sweep a no-op instead of a second invoice for the same month.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import relationship

from app.database import Base

#: How often a schedule issues. Kept as strings: a Postgres enum cannot be
#: extended without a migration that locks the table, and these are the whole
#: vocabulary a small business asks for.
FREQUENCIES = ("weekly", "monthly", "quarterly", "yearly")

ACTIVE = "active"
PAUSED = "paused"
ENDED = "ended"
STATUSES = (ACTIVE, PAUSED, ENDED)

ISSUED = "issued"
FAILED = "failed"
SKIPPED = "skipped"
RUN_STATUSES = (ISSUED, FAILED, SKIPPED)


class InvoiceSchedule(Base):
    """One standing instruction to bill somebody, with the date it runs next."""

    __tablename__ = "invoice_schedules"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)

    #: What the workspace calls it: "Monthly retainer", "AMC - Chennai Print".
    name = Column(String(200), nullable=False)
    contact_id = Column(Integer, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)

    frequency = Column(String(16), nullable=False)
    #: Every N weeks/months. 1 is the common case; 3 months is a quarter said the
    #: other way, and both are allowed because workspaces use both.
    interval_count = Column(Integer, nullable=False, server_default=text("1"))

    #: The first date it may issue, and the next date it will. Both are dates, not
    #: timestamps: "the 1st of the month" is a date a person recognises, and a
    #: timezone must not move it.
    start_on = Column(Date, nullable=False)
    next_run_on = Column(Date, nullable=False, index=True)
    #: Optional last date. A schedule that has passed it ends rather than issues.
    end_on = Column(Date, nullable=True)

    #: How many days after the run date the invoice falls due.
    due_in_days = Column(Integer, nullable=False, server_default=text("15"))
    #: Whether the customer is emailed the invoice when it is issued. Off unless
    #: somebody turns it on: an invoice appearing in the workspace is one thing, an
    #: email arriving is another.
    send_email = Column(Boolean, nullable=False, server_default=text("false"))

    status = Column(String(16), nullable=False, server_default=text("'active'"), index=True)
    #: Why the last run could not issue, in the issuer's own words. Cleared when a
    #: run succeeds. A schedule that is paused because of this shows it, which is
    #: the difference between a missed month and a silent one.
    last_error = Column(Text, nullable=True)
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    last_invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    items = relationship(
        "InvoiceScheduleItem",
        back_populates="schedule",
        cascade="all, delete-orphan",
        order_by="InvoiceScheduleItem.id",
    )

    __table_args__ = (
        CheckConstraint(
            "frequency IN ('weekly', 'monthly', 'quarterly', 'yearly')",
            name="ck_invoice_schedules_frequency",
        ),
        CheckConstraint(
            "status IN ('active', 'paused', 'ended')", name="ck_invoice_schedules_status"
        ),
        CheckConstraint("interval_count >= 1", name="ck_invoice_schedules_interval"),
        CheckConstraint("due_in_days >= 0", name="ck_invoice_schedules_due_days"),
        Index("ix_invoice_schedules_due", "status", "next_run_on"),
    )


class InvoiceScheduleItem(Base):
    """One line of a schedule, in the shape the issuer takes."""

    __tablename__ = "invoice_schedule_items"

    id = Column(Integer, primary_key=True)
    schedule_id = Column(
        Integer, ForeignKey("invoice_schedules.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id = Column(Integer, nullable=False, index=True)
    description = Column(String, nullable=False)
    quantity = Column(Numeric(12, 3), nullable=False, server_default=text("1"))
    unit_price = Column(Numeric(10, 2), nullable=False)
    hsn_sac = Column(String(8), nullable=True)
    unit = Column(String(16), nullable=True)
    tax_rate_bp = Column(Integer, nullable=False, server_default=text("0"))

    schedule = relationship("InvoiceSchedule", back_populates="items")


class InvoiceScheduleRun(Base):
    """One date on a schedule, and what happened on it."""

    __tablename__ = "invoice_schedule_runs"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    schedule_id = Column(
        Integer, ForeignKey("invoice_schedules.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_on = Column(Date, nullable=False)
    status = Column(String(16), nullable=False)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True)
    detail = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("schedule_id", "run_on", name="uq_invoice_schedule_runs_schedule_date"),
        CheckConstraint(
            "status IN ('issued', 'failed', 'skipped')", name="ck_invoice_schedule_runs_status"
        ),
    )
