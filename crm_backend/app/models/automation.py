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


class Sequence(Base):
    """
    A drip: more than one message, with waits between them and a way to stop.

    What the product had was one step. An Automation fires once per record - wait,
    then do one thing - and nothing cancels it, so "follow up three times unless
    they answer" could not be written down at all. This is the same idea with a
    list of steps and an exit.

    Off when created, like every other thing here that can reach a customer.
    """

    __tablename__ = "sequences"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    #: What starts it. The same closed vocabulary the automations use.
    trigger = Column(String(40), nullable=False)
    enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default="now()")
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default="now()")

    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_sequences_tenant_name"),)


class SequenceStep(Base):
    """One step of a sequence: wait this long, then do this."""

    __tablename__ = "sequence_steps"

    id = Column(Integer, primary_key=True)
    sequence_id = Column(Integer, ForeignKey("sequences.id", ondelete="CASCADE"), nullable=False, index=True)
    #: 1, 2, 3. The order is the position, not the id.
    position = Column(Integer, nullable=False)
    wait_minutes = Column(Integer, nullable=False, default=0, server_default="0")
    #: "send_template" or "create_task", the same two the automations act with.
    action = Column(String(40), nullable=False, default="send_template", server_default="send_template")
    channel = Column(String(20), nullable=True)
    template_id = Column(Integer, ForeignKey("whatsapp_templates.id", ondelete="SET NULL"), nullable=True)
    task_title = Column(String(200), nullable=True)

    __table_args__ = (
        UniqueConstraint("sequence_id", "position", name="uq_sequence_steps_position"),
        CheckConstraint("wait_minutes >= 0", name="ck_sequence_steps_wait"),
    )


class SequenceRun(Base):
    """
    One subject's place in one step of one sequence.

    The states are the automations' four plus "stopped", because a sequence ends
    early for a reason that is not a failure: the customer replied, or paid, or
    somebody switched the sequence off. Those are different from a send that
    broke, and the row says which happened in words.
    """

    __tablename__ = "sequence_runs"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    sequence_id = Column(Integer, ForeignKey("sequences.id", ondelete="CASCADE"), nullable=False, index=True)
    step_position = Column(Integer, nullable=False)
    subject_type = Column(String(20), nullable=False)
    subject_id = Column(Integer, nullable=False)
    due_at = Column(DateTime(timezone=True), nullable=False, index=True)
    state = Column(String(20), nullable=False, default="pending", server_default="pending")
    reason = Column(String(300), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default="now()")
    ran_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'done', 'skipped', 'failed', 'stopped')",
            name="ck_sequence_runs_state",
        ),
        # One run per step per subject: a trigger firing twice must not send the
        # same customer the same message twice.
        UniqueConstraint(
            "sequence_id", "subject_type", "subject_id", "step_position",
            name="uq_sequence_runs_step",
        ),
    )
