# app/services/message_search.py
"""
Searching what was actually said, inside one workspace.

The box that finds a contact by name also has to find "the customer who asked
about the delivery date", which means the message bodies. The index is a GIN
index on ``to_tsvector('simple', text)``; this module builds the matching
tsquery and nothing else.

Two decisions worth knowing:

* ``simple`` rather than ``english``. These messages mix English, transliterated
  Hindi and product codes, so stemming English words mangles the rest. The
  dictionary that changes nothing is the honest one.
* The last word is a prefix (``deliv:*``). Search runs while somebody is still
  typing, and a query that only matches whole words shows nothing until the word
  is finished, which reads as a broken box.

Every token is stripped to letters, digits and the characters that survive a
tsquery, so a message containing quotes, ``&`` or ``!`` cannot turn into a
syntax error, and no token can introduce an operator.
"""

import re
from datetime import datetime
from typing import List, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

#: How much of the message the caller gets back around the match.
SNIPPET_BEFORE = 40
SNIPPET_AFTER = 80

_TOKEN = re.compile(r"[0-9a-z]+", re.IGNORECASE)


def tokens(query: str) -> List[str]:
    """The words in the query, lowercased, with anything unsafe dropped."""
    return [t.lower() for t in _TOKEN.findall(query or "")]


def to_tsquery(query: str) -> Optional[str]:
    """
    The tsquery for a half-typed search, or None when there is nothing to look for.

    Every word must appear, and the last one may be unfinished.
    """
    words = tokens(query)
    if not words:
        return None
    parts = [f"{word}:*" if index == len(words) - 1 else word for index, word in enumerate(words)]
    return " & ".join(parts)


def snippet(body: Optional[str], query: str) -> str:
    """
    The message, cut around the first word that matched.

    Plain text, never markup: the caller renders it as a string, so a message
    that contains angle brackets cannot become anything else on the way.
    """
    body = (body or "").strip()
    if not body:
        return ""
    words = tokens(query)
    lowered = body.lower()
    hit = -1
    for word in words:
        found = lowered.find(word)
        if found != -1 and (hit == -1 or found < hit):
            hit = found
    if hit == -1:
        return body[: SNIPPET_BEFORE + SNIPPET_AFTER] + ("…" if len(body) > SNIPPET_BEFORE + SNIPPET_AFTER else "")
    start = max(0, hit - SNIPPET_BEFORE)
    end = min(len(body), hit + SNIPPET_AFTER)
    return ("…" if start else "") + body[start:end] + ("…" if end < len(body) else "")


class MessageHit:
    """One message that matched, with the conversation it belongs to."""

    __slots__ = ("message_id", "conversation_id", "customer_number", "snippet", "created_at")

    def __init__(self, message_id: int, conversation_id: int, customer_number: Optional[str], body: str, created_at: datetime):
        self.message_id = message_id
        self.conversation_id = conversation_id
        self.customer_number = customer_number
        self.snippet = body
        self.created_at = created_at


def search(db: Session, *, tenant_id: int, query: str, limit: int = 5) -> List[MessageHit]:
    """
    The newest messages in this workspace that match, newest first.

    Tenant-scoped in the query as well as by row-level security, the way every
    other read here is: a workspace's messages are never visible to another, and
    a viewer sees only what they could already open.
    """
    tsquery = to_tsquery(query)
    if tsquery is None:
        return []

    rows = db.execute(
        text(
            """
            SELECT m.id, m.conversation_id, m.text, m.created_at, c.customer_number
            FROM chat_messages m
            JOIN conversations c
              ON c.id = m.conversation_id AND c.tenant_id = m.tenant_id
            WHERE m.tenant_id = :tenant_id
              AND to_tsvector('simple', m.text) @@ to_tsquery('simple', :tsquery)
            ORDER BY m.created_at DESC NULLS LAST, m.id DESC
            LIMIT :limit
            """
        ),
        {"tenant_id": tenant_id, "tsquery": tsquery, "limit": limit},
    ).all()

    return [
        MessageHit(
            message_id=row[0],
            conversation_id=row[1],
            customer_number=row[4],
            body=snippet(row[2], query),
            created_at=row[3],
        )
        for row in rows
    ]
