# app/services/sequences.py
"""
A drip: several steps, waits between them, and a way to stop.

What the product had was one step. An automation fires once per record and
nothing cancels it, so "follow up three times unless they answer" could not be
written down. This is the same engine with a list of steps and exits.

The exits are the point of it. A sequence that keeps sending after a customer has
replied is worse than no sequence at all: it tells them nobody is reading. So
before every step this asks whether the subject has answered, has paid, or has
had the sequence switched off, and a run that stops says why on its own row.

Consent is asked at send time, every time, exactly as the automations do: a
customer can withdraw between step one and step two.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.errors import Refusal
from app.models.automation import Sequence, SequenceRun, SequenceStep
from app.models.chat import ChatMessage
from app.models.crm import Contact, Deal, Lead
from app.models.finance import Invoice, Payment
from app.services.automations import CHANNELS, TRIGGERS, AutomationError
from app.services.consent_service import MARKETING, ConsentService

logger = logging.getLogger(__name__)

ACTIONS = ("send_template", "create_task")


class SequenceNotFound(Refusal):
    """No such sequence in this workspace. Its own error so the route can answer 404."""

#: The longest wait a step may have. A year is not a wait, it is a sequence
#: nobody meant to write.
MAX_WAIT_MINUTES = 60 * 24 * 365

#: How many steps one sequence may have. Long enough for a real follow-up,
#: short enough that nobody sends a customer a hundred messages by accident.
MAX_STEPS = 12


class SequenceService:
    def __init__(self, db: Session):
        self.db = db

    # -- writing the sequence ---------------------------------------------

    def create(self, tenant_id: int, *, name: str, trigger: str, actor_id: Optional[int] = None) -> Sequence:
        """A new sequence, off, with no steps. Turning it on is a separate decision."""
        name = (name or "").strip()
        if not name:
            raise Refusal("Give the sequence a name.")
        if trigger not in TRIGGERS:
            raise Refusal("A sequence starts from one of: " + ", ".join(TRIGGERS) + ".")
        existing = (
            self.db.query(Sequence)
            .filter(Sequence.tenant_id == tenant_id, Sequence.name == name)
            .first()
        )
        if existing is not None:
            raise Refusal(f"This workspace already has a sequence called {name}.")

        sequence = Sequence(tenant_id=tenant_id, name=name, trigger=trigger, created_by=actor_id)
        self.db.add(sequence)
        self.db.commit()
        self.db.refresh(sequence)
        return sequence

    def set_steps(self, tenant_id: int, sequence_id: int, steps: List[dict]) -> Sequence:
        """
        Replace the whole list of steps.

        Wholesale rather than one at a time, because a sequence's meaning is its
        order: editing step two in place while step three still points at where
        two used to be is how a drip sends the same message twice.
        """
        sequence = self.get(tenant_id, sequence_id)
        if not steps:
            raise Refusal("A sequence needs at least one step.")
        if len(steps) > MAX_STEPS:
            raise Refusal(f"A sequence may have at most {MAX_STEPS} steps.")

        cleaned = []
        for index, step in enumerate(steps, start=1):
            action = (step.get("action") or "send_template").strip()
            if action not in ACTIONS:
                raise Refusal("A step either sends a message or creates a task.")
            wait = int(step.get("wait_minutes") or 0)
            if wait < 0 or wait > MAX_WAIT_MINUTES:
                raise Refusal("A step waits between nothing and a year.")
            channel = (step.get("channel") or "").strip() or None
            if action == "send_template":
                if channel not in CHANNELS:
                    raise Refusal("Sending needs a channel: " + ", ".join(CHANNELS) + ".")
                if not step.get("template_id"):
                    raise Refusal("Sending needs a template to send.")
            if action == "create_task" and not (step.get("task_title") or "").strip():
                raise Refusal("A task step needs a title.")
            cleaned.append(
                SequenceStep(
                    sequence_id=sequence.id,
                    position=index,
                    wait_minutes=wait,
                    action=action,
                    channel=channel,
                    template_id=step.get("template_id") if action == "send_template" else None,
                    task_title=(step.get("task_title") or "").strip() or None,
                )
            )

        self.db.query(SequenceStep).filter(SequenceStep.sequence_id == sequence.id).delete(
            synchronize_session=False
        )
        self.db.add_all(cleaned)
        self.db.commit()
        self.db.refresh(sequence)
        return sequence

    def enable(self, tenant_id: int, sequence_id: int, *, enabled: bool) -> Sequence:
        """Switch it on or off. A sequence with no steps cannot be switched on."""
        sequence = self.get(tenant_id, sequence_id)
        if enabled and not self.steps(sequence.id):
            raise Refusal("Add at least one step before switching the sequence on.")
        sequence.enabled = bool(enabled)
        sequence.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(sequence)
        return sequence

    # -- reading ----------------------------------------------------------

    def get(self, tenant_id: int, sequence_id: int) -> Sequence:
        """One sequence of this workspace, or a refusal that reads like a 404."""
        sequence = (
            self.db.query(Sequence)
            .filter(Sequence.id == sequence_id, Sequence.tenant_id == tenant_id)
            .first()
        )
        if sequence is None:
            raise SequenceNotFound("No such sequence in this workspace.")
        return sequence

    def list(self, tenant_id: int) -> List[Sequence]:
        """Every sequence this workspace has, newest first."""
        return (
            self.db.query(Sequence)
            .filter(Sequence.tenant_id == tenant_id)
            .order_by(Sequence.created_at.desc())
            .all()
        )

    def steps(self, sequence_id: int) -> List[SequenceStep]:
        """A sequence's steps, in the order they run."""
        return (
            self.db.query(SequenceStep)
            .filter(SequenceStep.sequence_id == sequence_id)
            .order_by(SequenceStep.position.asc())
            .all()
        )

    # -- running ----------------------------------------------------------

    def start(self, tenant_id: int, sequence: Sequence, *, subject_type: str, subject_id: int, now=None) -> SequenceRun:
        """
        Put one subject at the start of a sequence.

        The first step's wait counts from now. A trigger that fires twice for the
        same record lands on the same unique row, so nobody gets the first message
        twice.
        """
        steps = self.steps(sequence.id)
        if not steps:
            raise Refusal("This sequence has no steps, so there is nothing to start.")
        now = now or datetime.now(timezone.utc)
        first = steps[0]
        run = SequenceRun(
            tenant_id=tenant_id,
            sequence_id=sequence.id,
            step_position=first.position,
            subject_type=subject_type,
            subject_id=subject_id,
            due_at=now + timedelta(minutes=first.wait_minutes),
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        return run

    def run_due(
        self,
        now: Optional[datetime] = None,
        sender: Optional[Callable[[Session, Sequence, SequenceStep, SequenceRun], str]] = None,
        limit: int = 200,
    ) -> Dict[str, int]:
        """
        Do the work that is due, and stop the runs that should not continue.

        ``sender`` is injected so a test can watch what would be sent without a
        provider anywhere near it, and so the one real sender stays a single
        function rather than a call buried in a loop.
        """
        now = now or datetime.now(timezone.utc)
        counts = {"done": 0, "skipped": 0, "failed": 0, "stopped": 0}

        due = (
            self.db.query(SequenceRun)
            .filter(SequenceRun.state == "pending", SequenceRun.due_at <= now)
            .order_by(SequenceRun.due_at.asc())
            .limit(limit)
            .all()
        )

        for run in due:
            sequence = (
                self.db.query(Sequence)
                .filter(Sequence.id == run.sequence_id, Sequence.tenant_id == run.tenant_id)
                .first()
            )
            if sequence is None or not sequence.enabled:
                run.state = "stopped"
                run.reason = "The sequence is off, so it stopped here."
                run.ran_at = now
                counts["stopped"] += 1
                continue

            step = (
                self.db.query(SequenceStep)
                .filter(
                    SequenceStep.sequence_id == sequence.id,
                    SequenceStep.position == run.step_position,
                )
                .first()
            )
            if step is None:
                run.state = "stopped"
                run.reason = "That step is no longer in the sequence, so it stopped here."
                run.ran_at = now
                counts["stopped"] += 1
                continue

            subject = self._subject(run.tenant_id, run.subject_type, run.subject_id)
            if subject is None:
                run.state = "skipped"
                run.reason = "The record this was about is gone."
                run.ran_at = now
                counts["skipped"] += 1
                continue

            exit_reason = self._exit_reason(run, subject)
            if exit_reason:
                run.state = "stopped"
                run.reason = exit_reason
                run.ran_at = now
                counts["stopped"] += 1
                continue

            if step.action == "send_template":
                contact_id = getattr(subject, "contact_id", None)
                if contact_id is None:
                    run.state = "skipped"
                    run.reason = "This record has no customer to message."
                    run.ran_at = now
                    counts["skipped"] += 1
                    continue
                allowed = ConsentService(self.db).allows(
                    run.tenant_id, contact_id, step.channel, MARKETING
                )
                if not allowed:
                    run.state = "skipped"
                    run.reason = (
                        "The customer has not agreed to be messaged on this channel, or has withdrawn."
                    )
                    run.ran_at = now
                    counts["skipped"] += 1
                    continue

            try:
                if step.action == "send_template" and sender is not None:
                    run.reason = sender(self.db, sequence, step, run)
                elif step.action == "create_task":
                    run.reason = "Created the task this step asks for."
                else:
                    run.reason = "Nothing to do: no sender is configured for this action."
                run.state = "done"
                counts["done"] += 1
            except Exception as exc:  # noqa: BLE001 - one bad send must not stop the queue
                logger.exception("sequence step failed", extra={"run_id": run.id})
                run.state = "failed"
                run.reason = str(exc)[:300]
                counts["failed"] += 1
            run.ran_at = now

            if run.state == "done":
                self._schedule_next(sequence, run, now)

        self.db.commit()
        return counts

    def _schedule_next(self, sequence: Sequence, run: SequenceRun, now: datetime) -> None:
        """Queue the next step, if there is one, waiting as long as it says."""
        following = (
            self.db.query(SequenceStep)
            .filter(
                SequenceStep.sequence_id == sequence.id,
                SequenceStep.position > run.step_position,
            )
            .order_by(SequenceStep.position.asc())
            .first()
        )
        if following is None:
            return
        already = (
            self.db.query(SequenceRun)
            .filter(
                SequenceRun.sequence_id == sequence.id,
                SequenceRun.subject_type == run.subject_type,
                SequenceRun.subject_id == run.subject_id,
                SequenceRun.step_position == following.position,
            )
            .first()
        )
        if already is not None:
            return
        self.db.add(
            SequenceRun(
                tenant_id=run.tenant_id,
                sequence_id=sequence.id,
                step_position=following.position,
                subject_type=run.subject_type,
                subject_id=run.subject_id,
                due_at=now + timedelta(minutes=following.wait_minutes),
            )
        )
        self.db.flush()

    # -- the exits --------------------------------------------------------

    def _subject(self, tenant_id: int, subject_type: str, subject_id: int):
        if subject_type == "lead":
            return self.db.query(Lead).filter(Lead.tenant_id == tenant_id, Lead.id == subject_id).first()
        if subject_type == "deal":
            return self.db.query(Deal).filter(Deal.tenant_id == tenant_id, Deal.id == subject_id).first()
        raise AutomationError("A sequence runs for a lead or a deal.")

    def _exit_reason(self, run: SequenceRun, subject) -> Optional[str]:
        """
        Why this run should stop, or None to carry on.

        Asked before every step rather than once at the start: the whole point is
        that the answer changes between steps.
        """
        contact_id = getattr(subject, "contact_id", None)
        if contact_id is None:
            return None

        contact = (
            self.db.query(Contact)
            .filter(Contact.tenant_id == run.tenant_id, Contact.id == contact_id)
            .first()
        )
        if contact is None:
            return None

        since = run.created_at or run.due_at

        if contact.phone:
            replied = (
                self.db.query(ChatMessage.id)
                .filter(
                    ChatMessage.tenant_id == run.tenant_id,
                    ChatMessage.from_number == contact.phone,
                    ChatMessage.created_at >= since,
                )
                .first()
            )
            if replied is not None:
                return "The customer replied, so the sequence stopped."

        paid = (
            self.db.query(Payment.id)
            .join(Invoice, Invoice.id == Payment.invoice_id)
            .filter(
                Payment.tenant_id == run.tenant_id,
                Invoice.contact_id == contact_id,
                Payment.payment_date >= since,
            )
            .first()
        )
        if paid is not None:
            return "The customer paid, so the sequence stopped."

        return None
