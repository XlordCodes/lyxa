# app/models/task.py
"""
A thing somebody has to do, with a date on it.

A CRM that cannot say "call this person back on Thursday" is a spreadsheet with
extra steps. A task belongs to one workspace and to one person - the person who
will do it - and it points at whatever it is about: a contact, a deal, a lead or
a conversation. Those links are nullable because a task can be about none of
them, and it can be about more than one.

Nothing here sends anything. The daily sweep reads this table and raises a
notification for the owner; the task itself is the record of what was promised.
"""

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)

from app.database import Base

#: What a task can be. Kept as strings rather than an enum type: a Postgres enum
#: cannot be extended without a migration that locks the table, and these three
#: are the whole vocabulary.
TASK_STATUSES = ("open", "done", "cancelled")


class Task(Base):
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False)

    #: The person who will do it. Every task has one: a task nobody owns is a
    #: task nobody does, and the sweep would have nobody to notify.
    # Work does not disappear because the person assigned to it left: the task
    # stays, unowned, for somebody to pick up.
    owner_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    #: Who wrote it down, which is not always the owner.
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    title = Column(String(200), nullable=False)
    notes = Column(Text, nullable=True)

    #: When it is due, in UTC. Nullable: a task can be written down before anyone
    #: knows when it has to happen, and a made-up date is worse than none.
    due_at = Column(DateTime(timezone=True), nullable=True)

    status = Column(String(16), nullable=False, default="open", server_default=text("'open'"))
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # What it is about. At most one of these is set by the screens, but the
    # database does not insist: a task can legitimately be about a contact and
    # the deal they are negotiating.
    # The work survives the customer record: a task about somebody does not stop
    # mattering because the contact was removed.
    contact_id = Column(
        Integer, ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
    )
    deal_id = Column(Integer, ForeignKey("deals.id", ondelete="CASCADE"), nullable=True)
    lead_id = Column(Integer, ForeignKey("leads.id", ondelete="CASCADE"), nullable=True)
    conversation_id = Column(
        Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=True
    )

    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'done', 'cancelled')", name="ck_tasks_status"
        ),
        # A done task has a completion time and an open one does not. Written as a
        # constraint because the sweep and the screens both read it: a done task
        # with no completed_at is a task that will be chased forever.
        CheckConstraint(
            "(status = 'done' AND completed_at IS NOT NULL) OR (status <> 'done')",
            name="ck_tasks_done_has_completion",
        ),
        Index("ix_tasks_owner_due", "tenant_id", "owner_id", "status", "due_at"),
        Index("ix_tasks_contact", "tenant_id", "contact_id"),
        Index("ix_tasks_deal", "tenant_id", "deal_id"),
        Index("ix_tasks_lead", "tenant_id", "lead_id"),
        Index("ix_tasks_conversation", "tenant_id", "conversation_id"),
    )
