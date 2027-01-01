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

The same list answers "who can take a lead", so the lead rotation reads it
rather than its own query: a workspace that stops sending work to somebody on
leave should not have to say so twice.
"""

import logging
from typing import List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.roles import ROLE_ADMIN, ROLE_MEMBER
from app.models.auth import Role, User
from app.models.chat import Conversation
from app.services import notifications

logger = logging.getLogger(__name__)

#: Roles that can carry a conversation. A viewer cannot.
ASSIGNABLE_ROLES = (ROLE_ADMIN, ROLE_MEMBER)


def assignable_members(db: Session, tenant_id: int) -> List[User]:
    """
    The people in this workspace a conversation or a lead may be given to, by id.

    The same list answers both questions on purpose: a lead and a conversation
    are both work somebody has to act on, and the rule about who can act on it
    should not be written twice.
    """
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


def notify_assignee(
    *,
    tenant_id: int,
    user_id: Optional[int],
    conversation: Conversation,
    automatic: bool,
) -> bool:
    """
    Tell the person a conversation landed on them.

    ``automatic`` separates the two cases, because they are different news. A
    first message that was routed by the balancing rule reads as new work nobody
    chose; a hand reassignment reads as somebody handing it over. The title says
    which, so the bell does not read as a reassignment when no person decided
    anything.

    Runs through ``notifications.notify``, which writes on its own session after
    this one has committed and swallows its own failures: a bell that cannot be
    rung must never undo the assignment it describes.
    """
    if not user_id:
        return False
    who = conversation.customer_number or "A customer"
    try:
        return notifications.notify(
            tenant_id=tenant_id,
            user_ids=[user_id],
            kind="conversation_assigned",
            title=(
                f"New conversation: {who}"
                if automatic
                else f"{who} was assigned to you"
            ),
            body="Open the thread to reply.",
            link=f"/inbox?thread={conversation.id}",
        )
    except Exception:  # noqa: BLE001 - the assignment has already committed
        logger.exception(
            "Could not tell user %s about conversation %s", user_id, conversation.id
        )
        return False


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

    # Nobody chose this owner, so the bell is the only way the person learns the
    # thread is theirs. It runs after the commit, on its own session.
    notify_assignee(
        tenant_id=tenant_id,
        user_id=user_id,
        conversation=conversation,
        automatic=True,
    )
    return user_id
