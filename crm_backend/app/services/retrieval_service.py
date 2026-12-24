# app/services/retrieval_service.py
"""
Module: Retrieval
Context: Pod C - AI Access.

One search over every channel. A question about a conversation should not care
whether the answer arrived by email, on a call, in a note or over WhatsApp, so
this looks in one embeddings table and returns rows from whichever sources are
close.

Two modes, and it says which one it used:

- ``semantic`` - the query is embedded and the nearest rows are returned, ranked
  by distance. This is what answers "what did they ask about on the call" when
  the words in the question are not the words in the message.
- ``text`` - substring matching, used only when nothing is embedded yet. It is
  worse, and the answer says so rather than pretending the result is ranked by
  meaning.

There is always an embedder: the hosted model when a key is configured, and the
local one otherwise, so a deployment with no key still ranks by vector rather
than falling back to substring on every search.

Vectors from two models are not comparable, so a search is always within one
model's rows: the query is embedded with the model it is searching, and a
workspace whose rows were embedded by an older model is searched with that model
until the backfill has moved it on.

Tenant scoping is the caller's, passed positionally; a workspace never sees
another's rows even if the query forgot the filter, because the policy is armed
on the session.

A vector row whose source has since been deleted is skipped rather than returned
as a blank: retrieval answers with rows that still exist.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from app.core.phones import normalise_phone, phone_forms
from app.models.activity import Activity
from app.models.chat import ChatMessage, Conversation, Message
from app.models.crm import Contact
from app.models.embedding import SOURCE_ACTIVITY, SOURCE_CHAT_MESSAGE

logger = logging.getLogger(__name__)

MAX_ROWS = 25

_CHANNEL_LABELS = {
    "email": "Email",
    "calendar": "Calendar",
    "note": "Note",
    "transcript": "Transcript",
    "whatsapp": "WhatsApp",
}


def _label(channel: Optional[str]) -> str:
    return _CHANNEL_LABELS.get((channel or "").lower(), (channel or "Message").title())


def _stamp(value: Optional[datetime]) -> str:
    if not value:
        return "—"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.date().isoformat()


def _sender(activity: Activity) -> str:
    for person in activity.participants or []:
        if isinstance(person, dict) and str(person.get("role") or "").lower() in ("from", "organizer"):
            if person.get("address"):
                return str(person["address"])
    for person in activity.participants or []:
        if isinstance(person, dict) and person.get("address"):
            return str(person["address"])
    return "—"


@dataclass
class Retrieved:
    rows: List[List[str]]
    mode: str
    matched: int
    truncated: bool
    note: Optional[str] = None


class RetrievalService:
    def __init__(self, db: Session):
        self.db = db

    # --- the one query that spans channels --------------------------------

    def _models(self, tenant_id: int) -> List[str]:
        """The models this workspace actually has vectors from, newest first."""
        rows = self.db.execute(
            text(
                """
                SELECT model, MAX(updated_at) AS newest
                FROM embeddings
                WHERE tenant_id = :tenant_id
                GROUP BY model
                ORDER BY newest DESC
                """
            ),
            {"tenant_id": tenant_id},
        ).fetchall()
        return [row[0] for row in rows]

    def _nearest(
        self, tenant_id: int, vector: List[float], model: str, limit: int
    ) -> List[Tuple[str, int, float]]:
        sql = text(
            """
            SELECT source_type, source_id, embedding <=> :vec AS distance
            FROM embeddings
            WHERE tenant_id = :tenant_id AND model = :model
            ORDER BY distance ASC
            LIMIT :limit
            """
        )
        rows = self.db.execute(
            sql,
            {"vec": str(vector), "tenant_id": tenant_id, "model": model, "limit": limit * 3},
        ).fetchall()
        return [(row[0], int(row[1]), float(row[2])) for row in rows]

    def _contact_phone(self, tenant_id: int, contact_id: int) -> Optional[str]:
        row = (
            self.db.query(Contact.phone)
            .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
            .first()
        )
        # Canonical: the conversation's number is compared with this, and a
        # stored spelling that differs by a plus is the same customer.
        return normalise_phone(row[0]) if row and row[0] else None

    def _hydrate(
        self, tenant_id: int, hits: List[Tuple[str, int, float]], contact_id: Optional[int], limit: int
    ) -> List[List[str]]:
        wanted: Dict[str, List[int]] = {SOURCE_CHAT_MESSAGE: [], SOURCE_ACTIVITY: []}
        for source_type, source_id, _ in hits:
            if source_type in wanted:
                wanted[source_type].append(source_id)

        phone = self._contact_phone(tenant_id, contact_id) if contact_id else None
        found: Dict[Tuple[str, int], List[str]] = {}

        if wanted[SOURCE_ACTIVITY]:
            query = self.db.query(Activity).filter(
                Activity.tenant_id == tenant_id, Activity.id.in_(wanted[SOURCE_ACTIVITY])
            )
            if contact_id:
                query = query.filter(Activity.contact_id == contact_id)
            for activity in query.all():
                found[(SOURCE_ACTIVITY, activity.id)] = [
                    _stamp(activity.occurred_at),
                    _label(activity.channel),
                    _sender(activity),
                    (activity.body or "")[:200],
                ]

        if wanted[SOURCE_CHAT_MESSAGE]:
            if contact_id and not phone:
                # A customer with no phone has no WhatsApp thread here; the
                # honest result is nothing, not every conversation.
                pass
            else:
                query = self.db.query(ChatMessage).filter(
                    ChatMessage.tenant_id == tenant_id,
                    ChatMessage.id.in_(wanted[SOURCE_CHAT_MESSAGE]),
                )
                if contact_id:
                    query = query.join(
                        Conversation, ChatMessage.conversation_id == Conversation.id
                    ).filter(Conversation.customer_number.in_(phone_forms(phone)))
                for chat in query.all():
                    found[(SOURCE_CHAT_MESSAGE, chat.id)] = [
                        _stamp(chat.created_at),
                        "WhatsApp",
                        chat.from_number or "—",
                        (chat.text or "")[:200],
                    ]

        rows: List[List[str]] = []
        for source_type, source_id, _ in hits:
            row = found.get((source_type, source_id))
            if row is not None:
                rows.append(row)
            if len(rows) >= limit:
                break
        return rows

    # --- fallback ---------------------------------------------------------

    def _text_search(
        self, tenant_id: int, query: str, contact_id: Optional[int], limit: int
    ) -> List[List[str]]:
        like = f"%{query}%"
        found: List[List[str]] = []

        message_query = self.db.query(Message).filter(
            Message.tenant_id == tenant_id, Message.text.ilike(like)
        )
        if contact_id:
            message_query = message_query.filter(Message.contact_id == contact_id)
        for message in message_query.order_by(Message.created_at.desc()).limit(limit + 1).all():
            found.append([_stamp(message.created_at), "SMS", message.from_number or "—", (message.text or "")[:200]])

        phone = self._contact_phone(tenant_id, contact_id) if contact_id else None
        chat_query = self.db.query(ChatMessage).filter(
            ChatMessage.tenant_id == tenant_id, ChatMessage.text.ilike(like)
        )
        if contact_id:
            if phone:
                chat_query = chat_query.join(
                    Conversation, ChatMessage.conversation_id == Conversation.id
                ).filter(Conversation.customer_number.in_(phone_forms(phone)))
            else:
                chat_query = chat_query.filter(ChatMessage.id == -1)
        for chat in chat_query.order_by(ChatMessage.created_at.desc()).limit(limit + 1).all():
            found.append([_stamp(chat.created_at), "WhatsApp", chat.from_number or "—", (chat.text or "")[:200]])

        activity_query = self.db.query(Activity).filter(
            Activity.tenant_id == tenant_id,
            or_(Activity.body.ilike(like), Activity.subject.ilike(like)),
        )
        if contact_id:
            activity_query = activity_query.filter(Activity.contact_id == contact_id)
        for activity in activity_query.order_by(Activity.occurred_at.desc()).limit(limit + 1).all():
            found.append(
                [_stamp(activity.occurred_at), _label(activity.channel), _sender(activity), (activity.body or "")[:200]]
            )

        found.sort(key=lambda row: row[0], reverse=True)
        return found

    # --- the entry point --------------------------------------------------

    def search(
        self,
        tenant_id: int,
        query: str,
        contact_id: Optional[int] = None,
        limit: int = MAX_ROWS,
    ) -> Retrieved:
        """
        The rows that match a search term, and how they were found.

        An empty term answers nothing rather than everything, and the answer says
        which mode it used - the workspace's embedding model or plain text - so a
        screen can be honest about why a row came back.
        """
        term = (query or "").strip()
        limit = max(1, min(limit, MAX_ROWS))
        if not term:
            return Retrieved(rows=[], mode="text", matched=0, truncated=False)

        from app.services.embedding_service import active_model, embed_for_model

        # The active model first, then whatever older model this workspace still
        # has rows from. Each pass embeds the query with the model it searches,
        # so no two vectors from different spaces are ever compared.
        present = self._models(tenant_id)
        primary = active_model()
        order = ([primary] if primary in present else []) + [m for m in present if m != primary]

        for model in order[:3]:
            try:
                vector = embed_for_model(term, model, tenant_id=tenant_id)
            except Exception as exc:  # a model this deployment cannot produce
                logger.info("Cannot embed a query with %s: %s", model, type(exc).__name__)
                continue
            hits = self._nearest(tenant_id, vector, model, limit)
            rows = self._hydrate(tenant_id, hits, contact_id, limit)
            if rows:
                return Retrieved(
                    rows=rows,
                    mode="semantic",
                    matched=len(rows),
                    truncated=len(rows) >= limit,
                    note=f"Ranked by meaning across every channel, using {model}.",
                )
            # A semantic miss is not a reason to hide text matches.
            logger.info("Semantic search with %s matched nothing; trying the next.", model)

        rows = self._text_search(tenant_id, term, contact_id, limit)
        return Retrieved(
            rows=rows[:limit],
            mode="text",
            matched=len(rows[:limit]),
            truncated=len(rows) > limit,
            note="Matched on words, not meaning: nothing is embedded for this workspace yet."
            if rows
            else None,
        )
