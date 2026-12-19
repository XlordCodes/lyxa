# app/services/message_tombstones.py
"""
Module: Message Tombstones
Context: The record that a message id was handled, after its row is gone

One question, asked twice: has this workspace already dealt with this message id,
and was it deleted on purpose? The webhook asks it before storing anything; the
delete route and the erasure write the answer.

Inserting is idempotent on (workspace, wamid), so a message deleted twice - or a
message deleted by an erasure after somebody had already deleted it - does not
fail on the unique key.
"""

import logging
from typing import Iterable, Optional

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.message_tombstone import MessageTombstone

logger = logging.getLogger(__name__)


def record(
    db: Session,
    tenant_id: int,
    messages: Iterable[tuple[str, Optional[str]]],
    actor_id: Optional[int] = None,
) -> int:
    """
    Remember that these message ids were deleted.

    ``messages`` is (wamid, message_type) pairs. Rows already there are left
    alone: the first deletion is the one that happened.
    """
    rows = [
        {
            "tenant_id": tenant_id,
            "wamid": wamid,
            "message_type": message_type,
            "deleted_by": actor_id,
        }
        for wamid, message_type in messages
        if wamid
    ]
    if not rows:
        return 0

    statement = pg_insert(MessageTombstone).values(rows).on_conflict_do_nothing(
        index_elements=["tenant_id", "wamid"]
    )
    db.execute(statement)
    return len(rows)


def is_deleted(db: Session, tenant_id: int, wamid: Optional[str]) -> bool:
    """Whether this message id was deleted in this workspace."""
    if not wamid:
        return False
    return (
        db.query(MessageTombstone.id)
        .filter(MessageTombstone.tenant_id == tenant_id, MessageTombstone.wamid == wamid)
        .first()
        is not None
    )
