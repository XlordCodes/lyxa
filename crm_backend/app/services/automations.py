# app/services/automations.py
"""
Module: Automations
Context: Trigger, wait, send

When this happens, wait a bit, then do that - with two rules that decide whether
the feature is trustworthy.

**Consent is asked at the moment of sending, not when the rule is written.** A
rule can sit for weeks between a customer agreeing to be messaged and the
message going out, and a customer can withdraw in between. So every send asks
the same consent gate every other outbound path asks (ConsentService), and a
refusal is recorded on the run with the reason. That is also why a dry run
exists: it answers "who would this reach" without writing to anybody, so the
answer can be read before the rule is turned on.

**A trigger is a closed vocabulary of events this product already emits.** A rule
for an event that never fires is a rule nobody can test and nobody can trust.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.automation import Automation, AutomationRun
from app.models.crm import Deal, Lead
from app.services.consent_service import MARKETING, ConsentService

logger = logging.getLogger(__name__)

#: The events a rule may start from, and what a subject of that event is.
TRIGGERS: Dict[str, Dict[str, str]] = {
    "lead.created": {"subject": "lead", "label": "A lead is added"},
    "deal.stage_changed": {"subject": "deal", "label": "A deal moves stage"},
}

#: What a rule may do. Both are things the product already knows how to do.
ACTIONS: Dict[str, Dict[str, str]] = {
    "create_task": {"label": "Create a task", "needs": ("task_title",)},
    "send_template": {"label": "Send a message from a template", "needs": ("template_id",)},
}

CHANNELS = ("whatsapp", "email")

STATES = ("pending", "done", "skipped", "failed")

#: The longest wait a rule may have. A year is not a wait, it is a rule nobody
#: will remember writing.
MAX_WAIT_MINUTES = 60 * 24 * 30


class AutomationError(ValueError):
    """The rule cannot be saved as asked, and the message says why."""


class AutomationNotFound(LookupError):
    """A rule, lead or deal that is not in this workspace."""

    pass


def _clean_wait(value: Any) -> int:
    """The wait in minutes, refusing a bool, a fraction and anything out of range."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise AutomationError("The wait must be a whole number of minutes.")
    if value < 0 or value > MAX_WAIT_MINUTES:
        raise AutomationError(f"The wait must be between 0 and {MAX_WAIT_MINUTES} minutes.")
    return value


def clean_rule(
    trigger: str,
    action: str,
    wait_minutes: Any,
    channel: Optional[str],
    template_id: Optional[int],
    task_title: Optional[str],
) -> Dict[str, Any]:
    """Everything a rule needs, or a sentence saying what is wrong with it."""
    if trigger not in TRIGGERS:
        raise AutomationError("A rule starts from one of: " + ", ".join(TRIGGERS) + ".")
    if action not in ACTIONS:
        raise AutomationError("A rule does one of: " + ", ".join(ACTIONS) + ".")

    cleaned = {
        "trigger": trigger,
        "action": action,
        "wait_minutes": _clean_wait(wait_minutes),
        "channel": None,
        "template_id": None,
        "task_title": None,
    }

    if action == "send_template":
        if channel not in CHANNELS:
            raise AutomationError("Sending needs a channel: " + ", ".join(CHANNELS) + ".")
        if not template_id:
            raise AutomationError("Sending needs a template.")
        cleaned["channel"] = channel
        cleaned["template_id"] = int(template_id)
    else:
        title = (task_title or "").strip()
        if not title:
            raise AutomationError("A task needs a title.")
        cleaned["task_title"] = title[:200]

    return cleaned


def due_at_from(now: datetime, wait_minutes: int) -> datetime:
    """When a run queued at ``now`` becomes due: the wait added to it."""
    return now + timedelta(minutes=wait_minutes)


class AutomationService:
    def __init__(self, db: Session):
        """One service per request or worker pass, on this session."""
        self.db = db

    # -- the rules ---------------------------------------------------------

    def list(self, tenant_id: int) -> List[Automation]:
        """Every rule in the workspace, by name."""
        return (
            self.db.query(Automation)
            .filter(Automation.tenant_id == tenant_id)
            .order_by(Automation.name.asc())
            .all()
        )

    def get(self, tenant_id: int, automation_id: int) -> Automation:
        """The rule, or AutomationNotFound. Scoped to the workspace."""
        row = (
            self.db.query(Automation)
            .filter(Automation.tenant_id == tenant_id, Automation.id == automation_id)
            .first()
        )
        if row is None:
            raise AutomationNotFound("No such rule in this workspace.")
        return row

    def create(self, tenant_id: int, name: str, user_id: Optional[int], **rule) -> Automation:
        """
        Save a rule, off until somebody turns it on.

        The rule is checked by clean_rule first, and a name the workspace
        already uses is refused rather than made unique.
        """
        name = (name or "").strip()
        if not name:
            raise AutomationError("A rule needs a name.")
        cleaned = clean_rule(
            rule.get("trigger"),
            rule.get("action"),
            rule.get("wait_minutes", 0),
            rule.get("channel"),
            rule.get("template_id"),
            rule.get("task_title"),
        )
        row = Automation(tenant_id=tenant_id, name=name[:120], created_by=user_id, enabled=False, **cleaned)
        self.db.add(row)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise AutomationError(f"There is already a rule called {name}.")
        self.db.refresh(row)
        return row

    def update(self, tenant_id: int, automation_id: int, **changes) -> Automation:
        """
        Change a rule. The whole rule is re-checked when any part of it changes.

        A change to the trigger, the action, the wait, the channel, the template
        or the task title is validated as a complete rule rather than field by
        field, because a combination that is wrong is wrong even when each field
        on its own is fine.
        """
        row = self.get(tenant_id, automation_id)
        if "name" in changes and changes["name"] is not None:
            row.name = (changes["name"] or "").strip()[:120] or row.name
        if "enabled" in changes and changes["enabled"] is not None:
            row.enabled = bool(changes["enabled"])
        rule_keys = {"trigger", "action", "wait_minutes", "channel", "template_id", "task_title"}
        if rule_keys & set(changes):
            cleaned = clean_rule(
                changes.get("trigger", row.trigger),
                changes.get("action", row.action),
                changes.get("wait_minutes", row.wait_minutes),
                changes.get("channel", row.channel),
                changes.get("template_id", row.template_id),
                changes.get("task_title", row.task_title),
            )
            for key, value in cleaned.items():
                setattr(row, key, value)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise AutomationError(f"There is already a rule called {row.name}.")
        self.db.refresh(row)
        return row

    def delete(self, tenant_id: int, automation_id: int) -> None:
        """Delete the rule itself."""
        row = self.get(tenant_id, automation_id)
        self.db.delete(row)
        self.db.commit()

    # -- firing ------------------------------------------------------------

    def enqueue(self, tenant_id: int, trigger: str, subject_type: str, subject_id: int, now: Optional[datetime] = None) -> List[AutomationRun]:
        """
        Every enabled rule for this event gets a run, due after its wait.

        Called from the place the event already happens, in the same
        transaction, so a rule cannot miss an event that was written.
        """
        now = now or datetime.now(timezone.utc)
        wanted = TRIGGERS.get(trigger)
        if wanted is None:
            return []
        if wanted["subject"] != subject_type:
            return []

        rules = (
            self.db.query(Automation)
            .filter(
                Automation.tenant_id == tenant_id,
                Automation.trigger == trigger,
                Automation.enabled.is_(True),
            )
            .all()
        )
        made: List[AutomationRun] = []
        for rule in rules:
            # A savepoint per rule, not a bare flush: the duplicate case below
            # used to call rollback() on the whole transaction, which threw away
            # the runs that had already been queued for the other rules. One
            # event, several rules, and one of them already queued, would have
            # silently dropped the rest.
            save = self.db.begin_nested()
            run = AutomationRun(
                tenant_id=tenant_id,
                automation_id=rule.id,
                subject_type=subject_type,
                subject_id=subject_id,
                due_at=due_at_from(now, rule.wait_minutes or 0),
                state="pending",
            )
            self.db.add(run)
            try:
                save.commit()
                made.append(run)
            except IntegrityError:
                save.rollback()
                # Already queued for this subject: firing twice is the same
                # event arriving twice, and the customer must not be messaged
                # twice for it.
                logger.info("automation run already queued", extra={"automation_id": rule.id})
        return made

    # -- what would happen -------------------------------------------------

    def dry_run(self, tenant_id: int, automation_id: int, subject_type: str, subject_id: int, now: Optional[datetime] = None) -> Dict[str, Any]:
        """
        What this rule would do to this record, and whether it would be allowed.

        No writes at all. The consent answer here is the one the send would get
        right now, which is the point: a rule that has been sitting for a week
        can be checked before it is turned on.

        The answer is one sentence carrying the reason and the consequence
        together. Two statements - a state ("would not run") and a description
        ("would create the task") - leave a person to work out which one to
        believe; the sentence says both and the condition between them.
        """
        rule = self.get(tenant_id, automation_id)
        now = now or datetime.now(timezone.utc)
        what = self._what_it_would_do(rule, subject_type)
        watched = TRIGGERS.get(rule.trigger, {}).get("subject")

        answer: Dict[str, Any] = {
            "automation_id": rule.id,
            "name": rule.name,
            "enabled": rule.enabled,
            "trigger": rule.trigger,
            "action": rule.action,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "due_at": due_at_from(now, rule.wait_minutes or 0),
            "would_run": False,
            "allowed": False,
        }

        # A rule that watches leads can never be set off by a deal, whatever
        # else is true of the record, so that is the whole answer.
        if watched and watched != subject_type:
            answer["reason"] = (
                f"This rule watches {watched}s, so a {subject_type} would never set it off and "
                f"nothing would run; on a {watched} it would {self._what_it_would_do(rule, watched)}."
            )
            return answer

        contact = self._contact_for(tenant_id, subject_type, subject_id)
        allowed, refusal = self._consent(tenant_id, rule, contact)
        answer["allowed"] = allowed
        answer["would_run"] = bool(rule.enabled) and allowed

        if not rule.enabled:
            reason = f"The rule is off, so nothing would run; if it were on, it would {what}."
        elif not allowed:
            reason = f"{refusal.rstrip('.')}, so nothing would be sent; with consent it would {what}."
        else:
            reason = f"The rule is on, so it would {what}."
        answer["reason"] = reason
        return answer

    @staticmethod
    def _what_it_would_do(rule: Automation, subject_type: str) -> str:
        """The deed, in the words a person reading the sentence expects."""
        if rule.action == "send_template":
            return "send the template to this customer now"
        title = (rule.task_title or "").strip()
        if title:
            return f'create the task "{title}" for this {subject_type} now'
        return f"create a task for this {subject_type} now"

    def _contact_for(self, tenant_id: int, subject_type: str, subject_id: int):
        """The lead or deal a rule is about, or a refusal naming what is missing."""
        if subject_type == "lead":
            lead = self.db.query(Lead).filter(Lead.tenant_id == tenant_id, Lead.id == subject_id).first()
            if lead is None:
                raise AutomationNotFound("No such lead in this workspace.")
            return lead
        if subject_type == "deal":
            deal = self.db.query(Deal).filter(Deal.tenant_id == tenant_id, Deal.id == subject_id).first()
            if deal is None:
                raise AutomationNotFound("No such deal in this workspace.")
            return deal
        raise AutomationError("A rule runs for a lead or a deal.")

    def _consent(self, tenant_id: int, rule: Automation, subject) -> Tuple[bool, str]:
        """
        The same gate every outbound path asks, asked at send time.

        A rule can sit between a customer agreeing and the message going out, and
        a customer can withdraw in between. So this is not checked when the rule
        is written and remembered - it is asked now, every time.
        """
        if rule.action != "send_template":
            return True, ""
        contact_id = self._contact_id(subject)
        if contact_id is None:
            return False, "This record has no customer to message."
        allowed = ConsentService(self.db).allows(tenant_id, contact_id, rule.channel, MARKETING)
        if not allowed:
            return False, "The customer has not agreed to be messaged on this channel, or has withdrawn."
        return True, ""

    @staticmethod
    def _contact_id(subject) -> Optional[int]:
        """The customer behind a lead or a deal, or None when it has none."""
        return getattr(subject, "contact_id", None)

    # -- the run loop ------------------------------------------------------

    def run_due(
        self,
        now: Optional[datetime] = None,
        sender: Optional[Callable[[Session, Automation, AutomationRun], str]] = None,
        limit: int = 200,
    ) -> Dict[str, int]:
        """
        Do the work that is due.

        ``sender`` is injected so a test can watch what would be sent without a
        provider anywhere near it, and so the one real sender is a single
        function rather than a call buried in a loop.
        """
        now = now or datetime.now(timezone.utc)
        counts = {"done": 0, "skipped": 0, "failed": 0}

        due = (
            self.db.query(AutomationRun)
            .filter(AutomationRun.state == "pending", AutomationRun.due_at <= now)
            .order_by(AutomationRun.due_at.asc())
            .limit(limit)
            .all()
        )

        for run in due:
            rule = (
                self.db.query(Automation)
                .filter(Automation.id == run.automation_id, Automation.tenant_id == run.tenant_id)
                .first()
            )
            if rule is None or not rule.enabled:
                run.state = "skipped"
                run.reason = "The rule is off, so nothing was sent."
                run.ran_at = now
                counts["skipped"] += 1
                continue

            try:
                subject = self._contact_for(run.tenant_id, run.subject_type, run.subject_id)
            except (AutomationNotFound, AutomationError) as exc:
                run.state = "skipped"
                run.reason = str(exc)
                run.ran_at = now
                counts["skipped"] += 1
                continue

            allowed, reason = self._consent(run.tenant_id, rule, subject)
            if not allowed:
                run.state = "skipped"
                run.reason = reason
                run.ran_at = now
                counts["skipped"] += 1
                continue

            try:
                if rule.action == "send_template" and sender is not None:
                    run.reason = sender(self.db, rule, run)
                elif rule.action == "create_task":
                    run.reason = self._create_task(rule, subject)
                else:
                    run.reason = "Nothing to do: no sender is configured for this action."
                run.state = "done"
                counts["done"] += 1
            except Exception as exc:  # noqa: BLE001 - one bad send must not stop the queue
                logger.exception("automation run failed", extra={"run_id": run.id})
                run.state = "failed"
                run.reason = str(exc)[:300]
                counts["failed"] += 1
            run.ran_at = now

        self.db.commit()
        return counts

    def _create_task(self, rule: Automation, subject) -> str:
        """
        Create the task the rule asks for, and return the line the run records.

        A task nobody owns is a task nobody does: it never appears in anybody's
        list, and the reminder sweep has nobody to tell. So the task is given to
        the person who owns the record the rule fired on, then to whoever wrote
        the rule, then to the workspace's first person - the same chain the
        dunning task uses, for the same reason.
        """
        from app.models.auth import User
        from app.models.task import Task

        owner_id = (
            getattr(subject, "owner_id", None)
            or getattr(subject, "seller_id", None)
            or rule.created_by
        )
        if owner_id is None:
            row = (
                self.db.query(User.id)
                .filter(User.tenant_id == rule.tenant_id)
                .order_by(User.id)
                .first()
            )
            owner_id = row[0] if row else None

        task = Task(
            tenant_id=rule.tenant_id,
            owner_id=owner_id,
            created_by=rule.created_by,
            title=(rule.task_title or rule.name)[:200],
            status="open",
            contact_id=self._contact_id(subject),
            lead_id=subject.id if isinstance(subject, Lead) else None,
            deal_id=subject.id if isinstance(subject, Deal) else None,
        )
        self.db.add(task)
        self.db.flush()
        return f"Created the task {task.title} for {_who(self.db, owner_id)}."


def _who(db, user_id) -> str:
    """A person's name for a line somebody reads, or "nobody" when there is none."""
    if user_id is None:
        return "nobody"
    from app.models.auth import User

    person = db.query(User).filter(User.id == user_id).first()
    if person is None:
        return "somebody who has since left"
    return person.name or person.email
