# app/services/segments.py
"""
Module: Segments
Context: Campaigns

Which customers a campaign is for, as a small closed vocabulary that a person
can read back.

A segment is a list of rules joined by "all" or "any". Each rule names a field,
an operator and a value. The vocabulary is deliberately short: every field here
is one the product actually holds, and every rule is one a person can explain.
A free-form query language would let a workspace build a segment nobody can
audit, and the whole point of this screen is that a send can be explained.

Two answers are separate on purpose, and ``resolve`` returns both:

- ``matched`` is who the rules name, which is about the records.
- ``eligible`` is who among them may be messaged, which is about consent. A
  campaign never mixes the two: the screen shows both counts, and the send uses
  the second one.

Consent is not part of the vocabulary: it is the eligibility gate, the same one
every outbound path asks (ConsentService), so a segment cannot be used to get
around it and the same fact is not written in two places.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.segment import Segment
from app.services.consent_service import ConsentService

logger = logging.getLogger(__name__)

#: The fields a rule may name, and what each one means. Kept here so the screen,
#: the API and the resolver cannot disagree about the vocabulary.
#:
#: No field here is a boolean and no operator here is "is". Consent is the
#: reason: "is this customer opted in" looks like a rule and is not one a segment
#: may hold - eligibility is the gate in ConsentService, asked per contact and per
#: channel. A field added to this list needs three things: an entry here, a clause
#: in _rule_filter, and a wording in describe_definition.
FIELDS: Dict[str, Dict[str, Any]] = {
    "name": {
        "label": "Name",
        "ops": ("contains", "equals", "is_empty"),
        "type": "text",
    },
    "email": {
        "label": "Email",
        "ops": ("contains", "equals", "is_empty", "exists"),
        "type": "text",
    },
    "phone": {
        "label": "Phone",
        "ops": ("contains", "equals", "is_empty", "exists"),
        "type": "text",
    },
    "company": {
        "label": "Company",
        "ops": ("contains", "equals", "is_empty"),
        "type": "text",
    },
    "created_at": {
        "label": "Added to the CRM",
        "ops": ("before", "after"),
        "type": "date",
    },
}

MATCH_ALL = "all"
MATCH_ANY = "any"
MATCHES = (MATCH_ALL, MATCH_ANY)

#: How many rules one segment may hold. A rule list long enough to need a scroll
#: is a segment nobody will read before sending.
MAX_RULES = 12


class SegmentError(ValueError):
    """A segment definition the product cannot carry out. Carries a status."""

    status_code = 400

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class SegmentNotFound(SegmentError):
    """A segment id that is not in this workspace."""

    status_code = 404


def _date(value: Any, field_name: str) -> datetime:
    """A definition's date as an aware datetime; a naive value is taken to be UTC."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise SegmentError(f"'{field_name}' needs a date written as YYYY-MM-DD.")
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def validate_definition(definition: Any) -> Dict[str, Any]:
    """Check a definition against the vocabulary, and return it normalised."""
    if not isinstance(definition, dict):
        raise SegmentError("A segment is an object with 'match' and 'rules'.")

    match = str(definition.get("match") or MATCH_ALL).lower()
    if match not in MATCHES:
        raise SegmentError("'match' is either 'all' or 'any'.")

    rules = definition.get("rules")
    if not isinstance(rules, list) or not rules:
        raise SegmentError("A segment needs at least one rule.")
    if len(rules) > MAX_RULES:
        raise SegmentError(f"A segment holds at most {MAX_RULES} rules.")

    cleaned: List[Dict[str, Any]] = []
    for index, rule in enumerate(rules, start=1):
        if not isinstance(rule, dict):
            raise SegmentError(f"Rule {index} is not an object.")

        name = str(rule.get("field") or "").strip()
        spec = FIELDS.get(name)
        if spec is None:
            raise SegmentError(
                f"Rule {index} names '{name}', which is not a field a segment can use. "
                f"Use one of: {', '.join(FIELDS)}."
            )

        op = str(rule.get("op") or "").strip().lower()
        if op not in spec["ops"]:
            raise SegmentError(
                f"Rule {index} uses '{op}' on {spec['label']}, which takes: {', '.join(spec['ops'])}."
            )

        value = rule.get("value")
        if op in ("is_empty", "exists"):
            value = None
        elif spec["type"] == "date":
            value = _date(value, name).date().isoformat()
        else:
            value = "" if value is None else str(value).strip()
            if not value and op not in ("is_empty", "exists"):
                raise SegmentError(f"Rule {index} needs a value.")

        cleaned.append({"field": name, "op": op, "value": value})

    return {"match": match, "rules": cleaned}


def describe_definition(definition: Dict[str, Any]) -> str:
    """The segment in one sentence, for a screen or an audit line."""
    joiner = " and " if definition.get("match") == MATCH_ALL else " or "
    parts = []
    for rule in definition.get("rules", []):
        label = FIELDS[rule["field"]]["label"]
        op, value = rule["op"], rule["value"]
        if op == "is_empty":
            parts.append(f"{label} is empty")
        elif op == "exists":
            parts.append(f"{label} is set")
        elif op == "contains":
            parts.append(f"{label} contains '{value}'")
        elif op == "equals":
            parts.append(f"{label} is '{value}'")
        elif op in ("before", "after"):
            parts.append(f"{label} {op} {value}")
        else:  # pragma: no cover - validation makes this unreachable
            parts.append(f"{label} {op} {value}")
    return joiner.join(parts)


def _rule_filter(rule: Dict[str, Any]):
    """
    One rule as a clause over Contact.

    'company' is not a column: it reads the contact's custom fields, which is
    where a company name typed on a contact lives. Every other field is a column
    of that name.

    The clause carries no workspace: the query it is added to has already been
    filtered to one, so scoping here as well would be a second spelling of the
    same rule.
    """
    field_name, op, value = rule["field"], rule["op"], rule["value"]

    if field_name == "company":
        # ->> and not -> : the column is JSON, so -> gives back JSON text with
        # the quotes still on it, and "contains Acme" would be matching against
        # '"Acme Textiles"'. ->> is the same extraction the search index uses.
        column = Contact.custom_fields.op("->>")("company")
    else:
        column = getattr(Contact, field_name)

    if op == "contains":
        return column.ilike(f"%{value}%")
    if op == "equals":
        return func.lower(column) == str(value).lower()
    if op == "is_empty":
        return or_(column.is_(None), column == "")
    if op == "exists":
        return column.isnot(None) & (column != "")
    if op == "before":
        return column < _date(value, field_name)
    if op == "after":
        return column >= _date(value, field_name)
    raise SegmentError(f"'{op}' is not an operator this segment understands.")


@dataclass
class Resolution:
    """Who a segment names, and who among them may actually be messaged."""

    matched: List[Contact] = field(default_factory=list)
    eligible: List[Contact] = field(default_factory=list)
    skipped: List[Tuple[Contact, str]] = field(default_factory=list)

    @property
    def matched_count(self) -> int:
        """How many contacts the rules name."""
        return len(self.matched)

    @property
    def eligible_count(self) -> int:
        """How many of the matched may be messaged on the channel asked about."""
        return len(self.eligible)

    @property
    def skipped_count(self) -> int:
        """How many matched and cannot be messaged, each with its reason."""
        return len(self.skipped)


class SegmentService:
    def __init__(self, db: Session):
        """The session to read through, and the consent gate every send asks."""
        self.db = db
        self.consent = ConsentService(db)

    # --- stored segments ---------------------------------------------------

    def list(self, tenant_id: int) -> List[Segment]:
        """Every stored segment in the workspace, by name."""
        return (
            self.db.query(Segment)
            .filter(Segment.tenant_id == tenant_id)
            .order_by(Segment.name)
            .all()
        )

    def get(self, tenant_id: int, segment_id: int) -> Segment:
        """The stored segment, or a 404 scoped to the workspace."""
        row = (
            self.db.query(Segment)
            .filter(Segment.id == segment_id, Segment.tenant_id == tenant_id)
            .first()
        )
        if row is None:
            raise SegmentNotFound("Segment not found")
        return row

    def create(
        self, tenant_id: int, name: str, definition: Any, user_id: Optional[int] = None
    ) -> Segment:
        """
        Store a segment once its definition passes the vocabulary.

        A name the workspace already uses is refused rather than made unique,
        because two segments with one name is a list nobody can pick from.
        """
        name = (name or "").strip()
        if not name:
            raise SegmentError("A segment needs a name.")
        if len(name) > 120:
            raise SegmentError("A segment name is at most 120 characters.")
        cleaned = validate_definition(definition)

        if (
            self.db.query(Segment)
            .filter(Segment.tenant_id == tenant_id, func.lower(Segment.name) == name.lower())
            .first()
            is not None
        ):
            raise SegmentError("This workspace already has a segment with that name.", status_code=409)

        row = Segment(
            tenant_id=tenant_id, name=name, definition=cleaned, created_by=user_id
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def delete(self, tenant_id: int, segment_id: int) -> None:
        """Delete a stored segment. The contacts it named are not touched."""
        row = self.get(tenant_id, segment_id)
        self.db.delete(row)
        self.db.commit()

    # --- resolution --------------------------------------------------------

    def resolve(
        self, tenant_id: int, definition: Dict[str, Any], channel: str, purpose: str = "marketing"
    ) -> Resolution:
        """
        Who matches, and who among them may be messaged on this channel.

        The rules pick the records; consent decides who among them may be
        messaged, and it is asked per contact because consent lives in an
        append-only event log where the current answer is the latest event.
        Picking the right segment never makes a send compliant on its own.
        """
        cleaned = validate_definition(definition)
        # A merged contact is not a live record, so it is not a member of anything.
        query = self.db.query(Contact).filter(
            Contact.tenant_id == tenant_id, Contact.deleted_at.is_(None)
        )

        # A segment describes the records. Consent is not a rule it can hold:
        # eligibility is the gate below, answered per contact on the sending
        # channel, so the same fact cannot be written twice in two places that
        # later disagree.
        clauses = []
        for rule in cleaned["rules"]:
            clause = _rule_filter(rule)
            if clause is not None:
                clauses.append(clause)

        if clauses:
            combined = clauses[0] if len(clauses) == 1 else (
                _and(clauses) if cleaned["match"] == MATCH_ALL else or_(*clauses)
            )
            query = query.filter(combined)

        contacts = query.order_by(Contact.id).all()

        # "Matched" is who the rules name. Eligibility is decided per contact
        # below, so the preview reads matched = will receive + skipped.
        named = list(contacts)

        resolution = Resolution(matched=named)
        for contact in contacts:
            if not contact.email and channel == "email":
                resolution.skipped.append((contact, "no email address"))
                continue
            if not contact.phone and channel == "whatsapp":
                resolution.skipped.append((contact, "no phone number"))
                continue
            if not self.consent.allows(tenant_id, contact.id, channel, purpose):
                resolution.skipped.append((contact, f"no {purpose} consent on {channel}"))
                continue
            resolution.eligible.append(contact)

        return resolution

def _and(clauses):
    """The clauses joined with AND."""
    from sqlalchemy import and_

    return and_(*clauses)
