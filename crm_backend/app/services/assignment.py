# app/services/assignment.py
"""
Who a new conversation belongs to.

The next conversation goes to the workspace member carrying the fewest
conversations right now, and a tie goes to the lowest user id. That balances the
same way a rotating pointer does without storing a pointer anywhere, so nothing
can drift: a member who leaves, a conversation reassigned by hand and a burst of
inbound messages all still land on whoever has the least on their plate, and the
same data always gives the same answer.

Admins are assignable because a small workspace often has one admin and no
members at all. A viewer never is: a viewer cannot answer, so handing them a
conversation would park a customer with someone who cannot reply.
"""

import logging
from typing import List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.roles import ROLE_ADMIN, ROLE_MEMBER
from app.models.auth import Role, User
from app.models.chat import Conversation

logger = logging.getLogger(__name__)

#: Roles that can carry a conversation. A viewer cannot.
ASSIGNABLE_ROLES = (ROLE_ADMIN, ROLE_MEMBER)


def assignable_members(db: Session, tenant_id: int) -> List[User]:
    """The people in this workspace a conversation may be given to, by id."""
    return (
        db.query(User)
        .join(Role, User.role_id == Role.id)
        .filter(User.tenant_id == tenant_id, Role.name.in_(ASSIGNABLE_ROLES))
        .order_by(User.id)
        .all()
    )


def next_assignee_id(db: Session, tenant_id: int) -> Optional[int]:
    """The member with the fewest conversations, lowest id breaking a tie."""
    members = assignable_members(db, tenant_id)
    if not members:
        return None
    counts = dict(
        db.query(Conversation.assigned_user_id, func.count(Conversation.id))
        .filter(
            Conversation.tenant_id == tenant_id,
            Conversation.assigned_user_id.isnot(None),
        )
        .group_by(Conversation.assigned_user_id)
        .all()
    )
    return min(members, key=lambda user: (counts.get(user.id, 0), user.id)).id


def assign_new_conversation(db: Session, tenant_id: int, conversation: Conversation) -> Optional[int]:
    """
    Give a new conversation an owner, and return that owner's id.

    Called when a customer writes to a workspace that has never heard from them.
    A failure here must not lose the message: the conversation is already
    committed, and an unassigned conversation is exactly what the unassigned
    filter is for, so the error is logged and the thread stays unassigned.
    """
    try:
        user_id = next_assignee_id(db, tenant_id)
    except Exception:  # pragma: no cover - a broken workspace table must not drop mail
        logger.exception("Could not pick an assignee for conversation %s", conversation.id)
        return None
    if user_id is None:
        return None
    conversation.assigned_user_id = user_id
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return user_id
