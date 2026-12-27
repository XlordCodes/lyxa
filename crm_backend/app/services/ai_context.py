# app/services/ai_context.py
"""
Module: AI Conversation Context
Context: Pod C - AI Access.

A follow-up ("and last month?", "which of those is biggest?", "what did they
say about the price?") only works if the question before it is still in play.
The panel had none of that: every question was independent.

The window is rebuilt on the server, from ``ai_calls`` - the row the assistant
already writes for every question. The client never sends the conversation, only
an opaque conversation id; the turns, the functions and the arguments stay here.
That is the whole reason this reads a table instead of a request field: a client
that could send the history could also invent it.

What is carried:

- the last few questions, with the function each one ran and the arguments it
  ran with. Not the rows: the arguments are enough to run the same call again
  and read the rows, so a follow-up sees the data it is asking about without a
  second copy of the workspace's records sitting in a prompt.
- the entities those arguments resolved: one customer, one period, one stage.

The page the user is looking at is the same kind of thing: a deal page means a
deal, its lead and that lead's customer, and a question asked from there about
"them" means that customer. It is resolved here from the record, never from what
the client said the record was - the client sends a type and an id, and this
looks both up in the caller's workspace.

Carrying an entity forward makes it an argument to the next question, so it is
validated like one.

- On the way in: the customer must still exist in this tenant, the dates must
  still parse, the stage must still be a stage. Anything that fails is dropped,
  never repaired.
- On the way out: if the new question names a different customer, period or
  stage, the carried one is not offered to the model at all, and if the model
  submits it anyway the call is refused rather than answered about the wrong
  record. That check does not depend on the model following an instruction; it
  is enforced on the arguments.

The rule is one-sided on purpose: a doubt drops the entity. A dropped entity
costs one extra lookup. A stale one answers a question about somebody else, in
a confident sentence, with the wrong rows under it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.ai_call import AiCall
from app.models.crm import Contact, Deal, Lead
from app.services import deal_stages

# How much of the conversation is in play. Four turns is enough for "and last
# month?" after "and the one before that?", and small enough that the block
# stays a paragraph rather than a transcript.
TURN_LIMIT = 4
QUESTION_CHARS = 180
ARGUMENT_CHARS = 120
BLOCK_CHARS = 1400
CONTACT_MATCH_LIMIT = 5
TOKEN_LIMIT = 14

# Outcomes whose arguments were executed, so they describe something the user
# asked about. A refused call resolved nothing and carries nothing.
# What an earlier turn has to have been for its customer, period or stage to be
# in play for the next question. A cut or stopped answer still performed the
# lookup it performed: the rows are shown to the user, so "and their invoices?"
# means the same customer. Leaving those two out made a follow-up after a partial
# answer quietly start from nothing.
CARRYING_OUTCOMES = ("answered", "empty", "truncated", "partial")

# Argument names that hold a period, per function. The pair is kept as it was
# written so a resubmission of the same window can be recognised exactly.
PERIOD_FIELDS: Dict[str, Tuple[str, str]] = {
    "revenue_for_period": ("date_from", "date_to"),
    "list_deals": ("created_from", "created_to"),
    "deals_summary": ("created_from", "created_to"),
    "list_leads": ("created_from", "created_to"),
    "list_invoices": ("due_after", "due_before"),
}

MONTHS = (
    "january february march april may june july august september october november december "
    "jan feb mar apr may jun jul aug sep sept oct nov dec"
).split()
WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs fri sat sun".split()


_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_PERIOD_WORD = re.compile(
    r"\b(?:last|this|next|previous|past|current|ytd|q[1-4]|today|yesterday|tomorrow|"
    r"week|weeks|month|months|quarter|quarters|year|years|fortnight|weekend|"
    + "|".join(MONTHS)
    + "|"
    + "|".join(WEEKDAYS)
    + r")\b",
    re.IGNORECASE,
)
_NAME_TOKEN = re.compile(r"[A-Za-z][A-Za-z'&.\-]{2,}")
# Initials: "PS" for Priya Sharma. Two or three capital letters, which the
# three-letter rule above throws away. Only a contact whose initials match
# answers to one, so "OK" and "AI" cost a lookup and change nothing.
_INITIALS = re.compile(r"\b[A-Z]{2,3}\b")


class ContextConflict(Exception):
    """
    The model tried to apply a carried entity to a question that names a
    different one. The message is shown to the user.
    """


@dataclass(frozen=True)
class Turn:
    question: str
    function_name: Optional[str]
    arguments: Dict[str, Any]
    outcome: str
    row_count: Optional[int]
    created_at: Optional[datetime]


@dataclass(frozen=True)
class CarriedContact:
    id: int
    name: str


@dataclass(frozen=True)
class CarriedPeriod:
    start_field: Optional[str]
    start: Optional[str]
    end_field: Optional[str]
    end: Optional[str]

    def label(self) -> str:
        """The period in words, for a sentence about what was carried over."""
        if self.start and self.end:
            return f"{self.start} to {self.end}"
        if self.start:
            return f"on or after {self.start}"
        return f"on or before {self.end}"

    def pairs(self) -> List[Tuple[str, str]]:
        """The filters to apply, as (field, value) for the ones this period has."""
        out = []
        if self.start_field and self.start:
            out.append((self.start_field, self.start))
        if self.end_field and self.end:
            out.append((self.end_field, self.end))
        return out


@dataclass(frozen=True)
class Carried:
    """What earlier turns resolved, before the new question is taken into account."""

    contact: Optional[CarriedContact] = None
    period: Optional[CarriedPeriod] = None
    stages: Tuple[str, ...] = ()
    dropped: Tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Reading the arguments back
# ---------------------------------------------------------------------------

def _as_day(value: Any) -> Optional[str]:
    """A date argument as YYYY-MM-DD, or None when it is not one."""
    if not isinstance(value, str) or not _ISO.fullmatch(value.strip()):
        return None
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        return None


def _period_from(function_name: Optional[str], arguments: Dict[str, Any]) -> Optional[CarriedPeriod]:
    fields = PERIOD_FIELDS.get(function_name or "")
    if not fields:
        return None
    start_field, end_field = fields
    start = _as_day(arguments.get(start_field))
    end = _as_day(arguments.get(end_field))
    if not start and not end:
        return None
    return CarriedPeriod(
        start_field=start_field if start else None,
        start=start,
        end_field=end_field if end else None,
        end=end,
    )


def _stages_from(arguments: Dict[str, Any]) -> Tuple[str, ...]:
    """
    The stage names a tool call asked for, as they were written.

    Not filtered against a fixed list: the stages are rows, and a workspace may
    call one anything. ``resolve`` drops the ones this workspace does not have.
    """
    raw = arguments.get("stage")
    if not isinstance(raw, list):
        return ()
    return tuple(value for value in raw if isinstance(value, str) and value.strip())


def carried_from_turns(turns: Sequence[Turn]) -> Carried:
    """
    The entities the most recent turns resolved, newest first wins.

    Nothing is checked against the database here: that is ``resolve``'s job, so
    this stays a pure function over the recorded arguments.
    """
    contact: Optional[CarriedContact] = None
    period: Optional[CarriedPeriod] = None
    stages: Tuple[str, ...] = ()

    for turn in reversed(turns):
        arguments = turn.arguments or {}
        if contact is None:
            candidate = arguments.get("contact_id")
            if isinstance(candidate, int) and not isinstance(candidate, bool) and candidate > 0:
                contact = CarriedContact(id=candidate, name="")
        if period is None:
            period = _period_from(turn.function_name, arguments)
        if not stages:
            stages = _stages_from(arguments)

    return Carried(contact=contact, period=period, stages=stages)


def resolve(db: Session, tenant_id: int, carried: Carried) -> Carried:
    """
    Check what was carried against this workspace, and drop what no longer holds.

    A customer that has since been deleted, a period that is not a date, a stage
    that is not in the list: all dropped, and the reason is kept so the answer
    can say what it did not use.
    """
    dropped: List[str] = []

    contact = carried.contact
    if contact is not None:
        row = (
            db.query(Contact.id, Contact.name)
            .filter(Contact.tenant_id == tenant_id, Contact.id == contact.id)
            .first()
        )
        if row is None:
            dropped.append(f"customer id {contact.id} is no longer in this workspace")
            contact = None
        else:
            contact = CarriedContact(id=row.id, name=row.name or f"contact {row.id}")

    known = {stage.name.strip().lower() for stage in deal_stages.stages_for(db, tenant_id)}
    stages = tuple(stage for stage in carried.stages if stage.strip().lower() in known)
    if carried.stages and len(stages) != len(carried.stages):
        dropped.append("a deal stage that is not one of the workspace's stages")

    return Carried(contact=contact, period=carried.period, stages=stages, dropped=tuple(dropped))


# ---------------------------------------------------------------------------
# Reading the new question
# ---------------------------------------------------------------------------

def name_tokens(question: str) -> List[str]:
    """
    Words in the question that could be a customer's name.

    Capitalised, three letters or more. That is the whole filter: whether a
    word is a person is decided by whether a record answers to it, not by a
    list of English words. "Which" and "Show" come back as candidates, cost one
    indexed lookup each, and match nothing. An initial ("PS") and a surname
    ("Sharma") are candidates on the same terms, which a stoplist could never
    get right.
    """
    seen: List[str] = []
    text = question or ""
    for match in list(_NAME_TOKEN.finditer(text)) + list(_INITIALS.finditer(text)):
        word = match.group(0)
        if not word[0].isupper():
            continue
        lowered = word.lower().strip(".,'")
        if lowered in seen:
            continue
        seen.append(lowered)
        if len(seen) >= TOKEN_LIMIT:
            break
    return seen


def contacts_named(db: Session, tenant_id: int, question: str) -> List[Tuple[int, str]]:
    """
    Customers in this workspace whose name the question uses.

    Matches the whole name, its first word, its last word, or its initials
    against the name-like tokens, so "Priya", "Sharma", "Priya Sharma" and "PS"
    all find Priya Sharma. A name nothing here answers to is not found, which
    is the answer: the caller keeps the carried customer and tells the model the
    word went nowhere. Bounded by a limit, because this runs on every follow-up.
    """
    tokens = name_tokens(question)
    if not tokens:
        return []
    rows = (
        db.query(Contact.id, Contact.name)
        .filter(
            Contact.tenant_id == tenant_id,
            or_(
                func.lower(Contact.name).in_(tokens),
                func.lower(func.split_part(Contact.name, " ", 1)).in_(tokens),
                func.lower(func.split_part(Contact.name, " ", 2)).in_(tokens),
                # Initials: "PS" for Priya Sharma. One-word names produce a
                # single letter, which no three-letter token can equal.
                func.lower(
                    func.concat(
                        func.left(func.split_part(Contact.name, " ", 1), 1),
                        func.left(func.split_part(Contact.name, " ", 2), 1),
                    )
                ).in_(tokens),
            ),
        )
        .limit(CONTACT_MATCH_LIMIT)
        .all()
    )
    return [(row.id, row.name or f"contact {row.id}") for row in rows]


def mentions_period(question: str) -> bool:
    """
    Whether the question says which period it means.

    Any date, year, month, weekday or "last month"-shaped phrase counts. It does
    not have to be understood: if the question names a period, the carried one
    is not the period being asked about.
    """
    text = question or ""
    return bool(_ISO.search(text) or _YEAR.search(text) or _PERIOD_WORD.search(text))


def mentions_stages(question: str, stage_names: Sequence[str] = ()) -> Tuple[str, ...]:
    """
    The deal stages the question names, in the order they are listed.

    ``stage_names`` is the workspace's own list. Without it this falls back to the
    names every workspace starts with, which is all a caller with no database can
    know - a business that renamed "proposal" to "Quote" gets its stage recognised
    wherever the caller has the rows to pass.
    """
    names = tuple(stage_names) or tuple(name for name, *_rest in deal_stages.DEFAULT_STAGES)
    text = f" {re.sub(r'[^a-z]+', ' ', (question or '').lower())} "
    found = []
    for stage in names:
        needle = f" {re.sub(r'[^a-z]+', ' ', stage.lower()).strip()} "
        if needle.strip() and needle in text:
            found.append(stage)
    return tuple(found)


# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------

@dataclass
class ContextView:
    """
    What survives into this question, and what the model may not do with it.
    """

    conversation_id: Optional[str]
    turns: List[Turn]
    kept: Carried
    block: str
    carried_labels: List[str] = field(default_factory=list)
    dropped_labels: List[str] = field(default_factory=list)
    # Carried or on-screen values the question rules out. Submitting one is refused.
    forbidden_contact_ids: Tuple[int, ...] = ()
    forbidden_period: Optional[CarriedPeriod] = None
    forbidden_stages: Tuple[str, ...] = ()
    # Name-like words in the question that no contact in this workspace answers
    # to. Kept rather than acted on: the model asks who is meant.
    unresolved_names: List[str] = field(default_factory=list)
    # The page the question came from, named for the model.
    page_note: Optional[str] = None
    # The same thing for the person reading: a sentence, not a key-value dump.
    note: Optional[str] = None

    def guard(self, function_name: str, arguments: Dict[str, Any]) -> None:
        """
        Refuse a call that applies an entity this question ruled out.

        This is the enforcement half: the prompt tells the model not to use a
        superseded customer, and this makes it true even when it does.
        """
        arguments = arguments or {}

        if self.forbidden_contact_ids:
            submitted = arguments.get("contact_id")
            if submitted in self.forbidden_contact_ids:
                raise ContextConflict(
                    "that question names a different customer, so the one from earlier "
                    "in this conversation does not apply"
                )

        if self.forbidden_period is not None:
            for field_name, value in self.forbidden_period.pairs():
                if arguments.get(field_name) == value:
                    raise ContextConflict(
                        "that question names a different period, so the dates from earlier "
                        "in this conversation do not apply"
                    )

        if self.forbidden_stages:
            submitted = arguments.get("stage")
            if isinstance(submitted, list) and tuple(submitted) == tuple(self.forbidden_stages):
                raise ContextConflict(
                    "that question names a different stage, so the stage from earlier "
                    "in this conversation does not apply"
                )


def decide(
    question: str,
    *,
    conversation_id: Optional[str],
    turns: Sequence[Turn],
    carried: Carried,
    named_contacts: Sequence[Tuple[int, str]],
    page_contact: Optional[CarriedContact] = None,
    page_label: Optional[str] = None,
    stage_names: Sequence[str] = (),
) -> ContextView:
    """
    Work out what the new question leaves standing.

    Pure: everything it needs about the database is passed in. The order of the
    checks is the order of the risk - a customer named differently is the one
    that puts the wrong person's records under an answer.
    """
    # The page beats an earlier turn: what someone is looking at now is what
    # they are asking about.
    kept_contact = page_contact or carried.contact
    page_source = "the page you are on" if page_contact is not None else "earlier in this conversation"
    dropped: List[str] = list(carried.dropped)
    forbidden_contact_ids: Tuple[int, ...] = ()
    if page_contact is not None and carried.contact is not None and carried.contact.id != page_contact.id:
        dropped.append("the customer from earlier in this conversation, because the page is a different one")
        # The page supersedes it, so a call that still uses it is refused.
        forbidden_contact_ids = (carried.contact.id,)

    if kept_contact is not None:
        others = [row for row in named_contacts if row[0] != kept_contact.id]
        if others:
            forbidden_contact_ids = (kept_contact.id,)
            names = ", ".join(row[1] for row in others[:3])
            dropped.append(f"the customer from {page_source}, because this question names {names}")
            kept_contact = None

    # A capitalised word no record answers to does not drop the carried
    # customer. It is not evidence of a person: it is usually the first word of
    # the question. The model is told it went nowhere, so it can ask who is
    # meant rather than answer about the wrong customer.
    answered = set()
    for _, name in named_contacts:
        words = (name or "").split()
        answered.update(word.lower() for word in words)
        if words:
            answered.add("".join(word[0].lower() for word in words))
    if kept_contact is not None:
        answered.update(word.lower() for word in (kept_contact.name or "").split())
    unresolved_names = [token for token in name_tokens(question) if token not in answered]

    kept_period = carried.period
    forbidden_period: Optional[CarriedPeriod] = None
    if kept_period is not None and mentions_period(question):
        forbidden_period = kept_period
        dropped.append(f"the earlier period ({kept_period.label()}), because this question names a period")
        kept_period = None

    kept_stages = carried.stages
    forbidden_stages: Tuple[str, ...] = ()
    named_stages = mentions_stages(question, stage_names)
    if kept_stages and named_stages and set(named_stages) != set(kept_stages):
        forbidden_stages = kept_stages
        dropped.append(f"the earlier stage ({', '.join(kept_stages)}), because this question names a stage")
        kept_stages = ()

    kept = Carried(contact=kept_contact, period=kept_period, stages=kept_stages)
    labels: List[str] = []
    if kept_contact is not None:
        prefix = "on this page" if page_contact is not None and kept_contact.id == page_contact.id else "customer"
        labels.append(f"{prefix}: {kept_contact.name} (contact_id {kept_contact.id})")
    if kept_period is not None:
        labels.append(f"period: {kept_period.label()}")
    if kept_stages:
        labels.append(f"stage: {', '.join(kept_stages)}")

    view = ContextView(
        conversation_id=conversation_id,
        turns=list(turns),
        kept=kept,
        block="",
        carried_labels=labels,
        dropped_labels=dropped,
        forbidden_contact_ids=forbidden_contact_ids,
        forbidden_period=forbidden_period,
        forbidden_stages=forbidden_stages,
        unresolved_names=unresolved_names,
        page_note=f"The user is on {page_label}." if page_label else None,
        note=_sentence(kept, page_contact, page_label, dropped),
    )
    view.block = render_block(view)
    return view


def _render_arguments(arguments: Dict[str, Any]) -> str:
    parts = []
    for key in sorted(arguments or {}):
        value = arguments[key]
        if isinstance(value, (list, tuple)):
            rendered = "[" + ", ".join(str(item) for item in value) + "]"
        elif isinstance(value, bool):
            rendered = "true" if value else "false"
        else:
            rendered = str(value)
        parts.append(f"{key}={rendered}")
    text = ", ".join(parts) or "no arguments"
    return text[:ARGUMENT_CHARS]


def _sentence(
    kept: Carried,
    page_contact: Optional[CarriedContact],
    page_label: Optional[str],
    dropped: Sequence[str],
) -> Optional[str]:
    """
    What the answer carried, in words a salesperson reads without translating.

    "Continuing with Priya Sharma, the contact you have open." says the same
    thing as a key-value line with a contact id in it, and says it to a person
    rather than to a machine.
    """
    parts: List[str] = []
    if kept.contact is not None:
        if page_contact is not None and kept.contact.id == page_contact.id:
            parts.append(f"Asking about {kept.contact.name}, the contact you have open.")
        else:
            parts.append(f"Still about {kept.contact.name}.")
    if kept.period is not None:
        parts.append(f"For {kept.period.label()}.")
    if kept.stages:
        parts.append(f"Only deals in {', '.join(kept.stages)}.")
    if dropped:
        parts.append("Not used: " + "; ".join(dropped) + ".")
    return " ".join(parts) if parts else None


def render_block(view: ContextView) -> str:
    """
    The paragraph the model sees. Bounded, and trimmed from the oldest turn.

    A turn is kept only while the block fits, so a conversation with long
    questions cannot grow the prompt without limit.
    """
    if not view.turns and not view.carried_labels and not view.page_note:
        return ""

    turns = list(view.turns)
    while True:
        body: List[str] = []
        if view.page_note:
            body.extend([view.page_note, ""])
        if turns:
            body.append("Earlier in this conversation, oldest first:")
            for index, turn in enumerate(turns, start=1):
                question = " ".join((turn.question or "").split())[:QUESTION_CHARS]
                if turn.function_name:
                    ran = f"{turn.function_name}({_render_arguments(turn.arguments)})"
                    if turn.row_count is not None:
                        ran += f", {turn.row_count} row{'s' if turn.row_count != 1 else ''}"
                else:
                    ran = turn.outcome
                body.append(f'{index}. Q: "{question}" -> {ran}')
        if view.carried_labels:
            body.append("")
            body.append("In play for this question, unless the question says otherwise:")
            body.extend(f"- {label}" for label in view.carried_labels)
        body.append("")
        body.append(
            "To see the rows behind an earlier answer, call the same function with the same "
            "arguments again. If this question names a different customer, period or stage, "
            "ignore the ones above and use the new one."
        )
        text = "\n".join(body)
        if len(text) <= BLOCK_CHARS or len(turns) <= 1:
            return text[:BLOCK_CHARS]
        turns = turns[1:]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

PAGE_TYPES = ("contact", "lead", "deal")


def page_contact(
    db: Session, tenant_id: int, page_type: str, page_id: int
) -> Tuple[Optional[CarriedContact], Optional[str], Optional[str]]:
    """
    The customer behind the page the user is on.

    A contact page is the contact. A lead page is the lead's customer. A deal
    page is the customer behind the deal's lead, which is what makes "what did
    they say about pricing" work from a deal without naming anyone.

    Returns the customer, a label for the page, and the reason there is no
    customer when there is none. The record is looked up in the caller's
    workspace: a type and an id from the client are a claim about a record, and
    this is where the claim is checked.
    """
    if page_type not in PAGE_TYPES:
        return None, None, f"a page type this assistant does not know ({page_type})"

    if page_type == "contact":
        row = (
            db.query(Contact.id, Contact.name)
            .filter(Contact.tenant_id == tenant_id, Contact.id == page_id)
            .first()
        )
        if row is None:
            return None, None, f"contact {page_id} is not in this workspace"
        return CarriedContact(id=row.id, name=row.name or f"contact {row.id}"), f"contact {row.id}", None

    if page_type == "lead":
        row = (
            db.query(Lead.id, Lead.name, Lead.contact_id)
            .filter(Lead.tenant_id == tenant_id, Lead.id == page_id)
            .first()
        )
        if row is None:
            return None, None, f"lead {page_id} is not in this workspace"
        label = f"lead {row.id} ({row.name})"
        if not row.contact_id:
            return None, label, f"lead {row.id} has no customer attached"
        contact = (
            db.query(Contact.id, Contact.name)
            .filter(Contact.tenant_id == tenant_id, Contact.id == row.contact_id)
            .first()
        )
        if contact is None:
            return None, label, f"the customer on lead {row.id} is no longer in this workspace"
        return CarriedContact(id=contact.id, name=contact.name or f"contact {contact.id}"), label, None

    # deal: the customer behind its lead.
    row = (
        db.query(Deal.id, Deal.lead_id, Lead.contact_id, Lead.name)
        .join(Lead, Deal.lead_id == Lead.id)
        .filter(Deal.tenant_id == tenant_id, Deal.id == page_id, Lead.tenant_id == tenant_id)
        .first()
    )
    if row is None:
        return None, None, f"deal {page_id} is not in this workspace"
    label = f"deal {row.id}"
    if not row.contact_id:
        return None, label, f"the lead behind deal {row.id} has no customer attached"
    contact = (
        db.query(Contact.id, Contact.name)
        .filter(Contact.tenant_id == tenant_id, Contact.id == row.contact_id)
        .first()
    )
    if contact is None:
        return None, label, f"the customer behind deal {row.id} is no longer in this workspace"
    return CarriedContact(id=contact.id, name=contact.name or f"contact {contact.id}"), label, None


def load_turns(
    db: Session,
    *,
    tenant_id: int,
    user_id: Optional[int],
    conversation_id: Optional[str],
    limit: int = TURN_LIMIT,
) -> List[Turn]:
    """
    The last few turns of this conversation, oldest first.

    Scoped to the caller's workspace and user, so an id guessed or reused from
    somewhere else reads nothing rather than someone else's questions.
    """
    if not conversation_id:
        return []
    now = datetime.now(timezone.utc)
    rows = (
        db.query(AiCall)
        .filter(
            AiCall.tenant_id == tenant_id,
            AiCall.user_id == user_id,
            AiCall.conversation_id == conversation_id,
            AiCall.outcome.in_(CARRYING_OUTCOMES),
            # Expired context is not context. Checked here as well as by the
            # nightly prune, so a lagging or failed prune cannot leak it.
            AiCall.expires_at.isnot(None),
            AiCall.expires_at > now,
        )
        .order_by(AiCall.created_at.desc(), AiCall.id.desc())
        .limit(limit)
        .all()
    )
    turns = [
        Turn(
            question=row.question or "",
            function_name=row.function_name,
            arguments=row.arguments if isinstance(row.arguments, dict) else {},
            outcome=row.outcome,
            row_count=row.row_count,
            created_at=row.created_at,
        )
        for row in reversed(rows)
    ]
    return turns


def build(
    db: Session,
    *,
    tenant_id: int,
    user_id: Optional[int],
    conversation_id: Optional[str],
    question: str,
    page_type: Optional[str] = None,
    page_id: Optional[int] = None,
) -> ContextView:
    """Everything the ask service needs about the conversation, for one question."""
    turns = load_turns(db, tenant_id=tenant_id, user_id=user_id, conversation_id=conversation_id)
    carried = resolve(db, tenant_id, carried_from_turns(turns))

    page: Optional[CarriedContact] = None
    page_label: Optional[str] = None
    page_dropped: Optional[str] = None
    if page_type and page_id:
        page, page_label, page_dropped = page_contact(db, tenant_id, page_type, page_id)
        if page is None and page_dropped:
            carried = Carried(
                contact=carried.contact,
                period=carried.period,
                stages=carried.stages,
                dropped=carried.dropped + (f"the page you are on: {page_dropped}",),
            )

    named = (
        contacts_named(db, tenant_id, question)
        if (page or carried.contact) is not None
        else []
    )
    return decide(
        question,
        conversation_id=conversation_id,
        turns=turns,
        carried=carried,
        named_contacts=named,
        page_contact=page,
        page_label=page_label,
        stage_names=[stage.name for stage in deal_stages.stages_for(db, tenant_id)],
    )


def render_for_record(view: ContextView) -> Optional[str]:
    """A one-line note of what was carried, for the ai_calls row. Never the rows."""
    if not view.carried_labels:
        return None
    return json.dumps({"carried": view.carried_labels, "dropped": view.dropped_labels}, default=str)
