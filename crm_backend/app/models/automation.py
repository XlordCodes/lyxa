# app/models/automation.py
"""
Module: Automations
Context: Trigger, wait, send

The shape a small business asks for first: when this happens, wait a bit, then
do that. Two tables, because the two questions are different - what the
workspace decided should happen, and what actually happened for one record.

Nothing here sends anything. ``Automation`` is the rule; ``AutomationRun`` is one
subject's place in it, with a due time, a state and the sentence that says why it
is in that state. A run that was refused for consent says so, on the row, so
"why did nobody message this customer" is a question with an answer.
"""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)

from app.database import Base


class Automation(Base):
    __tablename__ = "automations"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    name = Column(String(120), nullable=False)

    #: What starts it. A closed vocabulary in app/services/automations.py - only
    #: events the product actually emits, so a rule cannot be saved for
    #: something that never happens.
    trigger = Column(String(40), nullable=False)

    #: How long to wait before acting. Zero is allowed and means "at the next
    #: run", which is the honest meaning of "immediately" in a queued system.
    wait_minutes = Column(Integer, nullable=False, default=0, server_default="0")

    #: What to do. "create_task" or "send_template".
    action = Column(String(40), nullable=False)
    channel = Column(String(20), nullable=True)
    template_id = Column(Integer, ForeignKey("whatsapp_templates.id", ondelete="SET NULL"), nullable=True)
    task_title = Column(String(200), nullable=True)

    #: Off when created, like every other thing in this product that can reach a
    #: customer. Turning it on is a person's decision.
    enabled = Column(Boolean, nullable=False, default=False, server_default="false")

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default="now()")
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default="now()")

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_automations_tenant_name"),
        CheckConstraint("wait_minutes >= 0", name="ck_automations_wait"),
    )


class AutomationRun(Base):
    __tablename__ = "automation_runs"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    automation_id = Column(Integer, ForeignKey("automations.id", ondelete="CASCADE"), nullable=False, index=True)

    #: What the rule fired for: a lead or a deal. Kept as a type and an id so
    #: one table holds both, and so a deleted record leaves a run that can still
    #: say what it was about.
    subject_type = Column(String(20), nullable=False)
    subject_id = Column(Integer, nullable=False)

    due_at = Column(DateTime(timezone=True), nullable=False, index=True)

    #: pending, done, skipped, failed.
    state = Column(String(20), nullable=False, default="pending", server_default="pending")
    #: Why it is in that state, in words a person can read.
    reason = Column(String(300), nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, server_default="now()")
    ran_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'done', 'skipped', 'failed')", name="ck_automation_runs_state"
        ),
        # One run per rule per subject: firing the same trigger twice must not
        # send the same customer the same message twice.
        UniqueConstraint("automation_id", "subject_type", "subject_id", name="uq_automation_runs_subject"),
    )
