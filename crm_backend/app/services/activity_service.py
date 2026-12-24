# app/services/activity_service.py
"""
Module: Activity Capture Service
Context: Pod C - AI Access.

Writes and reads the raw activity record: an email, a calendar event, a note, a
transcript. Same conventions as the WhatsApp path in ``chat_service``, because
a second shape for the same idea is how a codebase ends up with two answers to
"what did this customer say".

Three rules this service keeps:

- **Tenant first.** Every query filters ``tenant_id``, and the caller passes the
  authenticated workspace, never a value from a request body or a model.
- **A redelivery is a no-op.** Webhooks and feed pollers retry. The unique key on
  (tenant_id, external_id) is the real guard; the pre-check is only there to
  avoid a pointless insert, and the IntegrityError path hands back the winner.
- **Store what arrived.** No summarising, no rewriting the body. Deriving is a
  later job, done from these rows.

Linking is best-effort: an activity with a known contact is linked, one whose
sender matches nothing is still kept, so the text is searchable until someone
links it.
"""

import logging
from datetime import datetime, timezone
from typing import Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.phones import normalise_phone, phone_forms
from app.models.activity import CHANNELS, DIRECTIONS, Activity
from app.models.crm import Contact, Lead

logger = logging.getLogger(__name__)

# A pasted transcript can be long. A pasted 5 MB file is not a transcript, and
# letting it in makes every later search slower for everyone in the workspace.
MAX_BODY_CHARS = 200_000
MAX_SUBJECT_CHARS = 500


class ActivityError(ValueError):
    """A capture the service refuses, with a message safe to show the user."""


def _as_list(participants: Optional[Iterable]) -> Optional[List]:
    if participants is None:
        return None
    out = []
    for p in participants:
        if isinstance(p, str):
            out.append({"address": p})
        elif isinstance(p, dict):
            out.append({k: v for k, v in p.items() if v is not None})
        else:
            raise ActivityError("Each participant must be a string or an object with an address.")
    return out or None


def _participant_addresses(participants: Optional[Sequence[dict]]) -> Tuple[List[str], List[str]]:
    emails, phones = [], []
    for p in participants or []:
        for key in ("address", "email"):
            value = p.get(key) if isinstance(p, dict) else None
            if value and "@" in str(value):
                emails.append(str(value).strip().lower())
        value = p.get("phone") if isinstance(p, dict) else None
        if value:
            # Every spelling, because the contact or lead row it is matched
            # against may have been written before the door canonicalised.
            phones.extend(sorted(phone_forms(str(value))))
    return emails, phones


def _find_contact(db: Session, tenant_id: int, emails: List[str], phones: List[str]) -> Optional[int]:
    if not emails and not phones:
        return None
    conditions = []
    if emails:
        conditions.append(Contact.email.in_(emails))
    if phones:
        conditions.append(Contact.phone.in_(phones))
    row = (
        db.query(Contact.id)
        .filter(Contact.tenant_id == tenant_id, or_(*conditions))
        .order_by(Contact.id)
        .first()
    )
    return row[0] if row else None


def _find_lead(db: Session, tenant_id: int, emails: List[str], phones: List[str]) -> Optional[int]:
    if not emails and not phones:
        return None
    conditions = []
    if emails:
        conditions.append(Lead.email.in_(emails))
    if phones:
        conditions.append(Lead.phone.in_(phones))
    row = (
        db.query(Lead.id)
        .filter(Lead.tenant_id == tenant_id, or_(*conditions))
        .order_by(Lead.id.desc())
        .first()
    )
    return row[0] if row else None


class ActivityService:
    def __init__(self, db: Session):
        self.db = db

    # --- write -----------------------------------------------------------

    def capture(
        self,
        tenant_id: int,
        channel: str,
        body: str,
        occurred_at: Optional[datetime] = None,
        direction: str = "inbound",
        subject: Optional[str] = None,
        participants: Optional[Iterable] = None,
        thread_key: Optional[str] = None,
        external_id: Optional[str] = None,
        contact_id: Optional[int] = None,
        lead_id: Optional[int] = None,
    ) -> Tuple[Activity, bool]:
        """Store one activity. Returns (row, created). A duplicate returns (existing, False)."""
        if not tenant_id:
            raise ActivityError("A workspace is required.")
        channel = (channel or "").strip().lower()
        if channel not in CHANNELS:
            raise ActivityError(f"channel must be one of {', '.join(CHANNELS)}.")
        direction = (direction or "inbound").strip().lower()
        if direction not in DIRECTIONS:
            raise ActivityError(f"direction must be one of {', '.join(DIRECTIONS)}.")
        if not body or not body.strip():
            raise ActivityError("An activity needs some text.")
        if len(body) > MAX_BODY_CHARS:
            raise ActivityError(f"That text is too long to store ({len(body)} characters, limit {MAX_BODY_CHARS}).")
        if subject and len(subject) > MAX_SUBJECT_CHARS:
            subject = subject[:MAX_SUBJECT_CHARS]

        if external_id is not None:
            external_id = str(external_id).strip() or None
            if external_id and len(external_id) > 255:
                raise ActivityError("external_id is too long.")
        if external_id:
            existing = (
                self.db.query(Activity)
                .filter(Activity.tenant_id == tenant_id, Activity.external_id == external_id)
                .first()
            )
            if existing is not None:
                return existing, False

        when = occurred_at or datetime.now(timezone.utc)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)

        people = _as_list(participants)
        emails, phones = _participant_addresses(people)

        # A caller may name the contact explicitly. A caller that does not gets
        # a match on the sender, or nothing - never a guess across tenants.
        if contact_id is not None:
            owned = (
                self.db.query(Contact.id)
                .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
                .first()
            )
            if owned is None:
                raise ActivityError("That contact is not in this workspace.")
        else:
            contact_id = _find_contact(self.db, tenant_id, emails, phones)

        if lead_id is not None:
            owned = (
                self.db.query(Lead.id)
                .filter(Lead.id == lead_id, Lead.tenant_id == tenant_id)
                .first()
            )
            if owned is None:
                raise ActivityError("That lead is not in this workspace.")
        else:
            lead_id = _find_lead(self.db, tenant_id, emails, phones)

        row = Activity(
            tenant_id=tenant_id,
            channel=channel,
            direction=direction,
            occurred_at=when,
            subject=subject,
            body=body,
            participants=people,
            thread_key=thread_key,
            external_id=external_id,
            contact_id=contact_id,
            lead_id=lead_id,
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(row)
        try:
            self.db.commit()
        except IntegrityError:
            # Two deliveries raced past the check above. The unique key is the
            # real guard; hand back the winner.
            self.db.rollback()
            if external_id:
                existing = (
                    self.db.query(Activity)
                    .filter(Activity.tenant_id == tenant_id, Activity.external_id == external_id)
                    .first()
                )
                if existing is not None:
                    logger.info("Concurrent duplicate capture for %s; keeping the stored row.", external_id)
                    return existing, False
            raise
        self.db.refresh(row)
        return row, True

    # --- read ------------------------------------------------------------

    def for_contact(self, tenant_id: int, contact_id: int, limit: int = 25) -> List[Activity]:
        """This customer's activity, newest first, at most 25 rows."""
        return (
            self.db.query(Activity)
            .filter(Activity.tenant_id == tenant_id, Activity.contact_id == contact_id)
            .order_by(Activity.occurred_at.desc(), Activity.id.desc())
            .limit(max(1, min(limit, 25)))
            .all()
        )

    def for_lead(self, tenant_id: int, lead_id: int, limit: int = 25) -> List[Activity]:
        """This lead's activity, newest first, at most 25 rows."""
        return (
            self.db.query(Activity)
            .filter(Activity.tenant_id == tenant_id, Activity.lead_id == lead_id)
            .order_by(Activity.occurred_at.desc(), Activity.id.desc())
            .limit(max(1, min(limit, 25)))
            .all()
        )

    def search(
        self,
        tenant_id: int,
        query: str,
        contact_id: Optional[int] = None,
        limit: int = 25,
    ) -> List[Activity]:
        """
        Activity whose body or subject contains the term.

        An empty term answers nothing rather than everything: a search box that
        was cleared should not turn into "show me the whole history".
        """
        term = (query or "").strip()
        if not term:
            return []
        pattern = f"%{term}%"
        q = self.db.query(Activity).filter(
            Activity.tenant_id == tenant_id,
            or_(Activity.body.ilike(pattern), Activity.subject.ilike(pattern)),
        )
        if contact_id is not None:
            q = q.filter(Activity.contact_id == contact_id)
        return (
            q.order_by(Activity.occurred_at.desc(), Activity.id.desc())
            .limit(max(1, min(limit, 25)))
            .all()
        )
