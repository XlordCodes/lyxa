# app/api/inbox_assign.py
"""
Conversation assignment: who in the workspace is carrying a thread.

Reads are open to any role, because assignment is shown in the inbox a viewer
may already read. Changing it is a member's job: it decides whose queue a
customer lands in, and a viewer cannot answer.
"""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.authentication.deps import get_current_user
from app.core.permissions import require_member, require_viewer
from app.core.roles import ROLE_VIEWER
from app.models.crm import Contact
from app.models.finance import Invoice
from app.core.phones import normalise_phone
from app.database import get_db
from app.models.auth import Role, User
from app.models.chat import Conversation
from app.services import assignment, contact_identity

router = APIRouter()


class ConversationRow(BaseModel):
    """A thread with its owner, as the inbox list shows it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_number: Optional[str] = None
    last_message_at: Optional[datetime] = None
    assigned_user_id: Optional[int] = None
    assigned_user_name: Optional[str] = None
    #: The contact this number belongs to here, when one does. Both are null for
    #: a number nobody has saved, which is the inbox's cue to offer adding them.
    contact_id: Optional[int] = None
    contact_name: Optional[str] = None


class AssigneeRow(BaseModel):
    id: int
    name: Optional[str] = None
    email: str
    role: Optional[str] = None


class AssignIn(BaseModel):
    user_id: Optional[int] = None


class SendableInvoice(BaseModel):
    """An invoice this workspace issued, as the send menu shows it."""

    id: int
    invoice_number: Optional[str] = None
    status: Optional[str] = None
    due_date: Optional[datetime] = None
    total_amount: Optional[str] = None
    currency: Optional[str] = None


@router.get("/conversations", response_model=List[ConversationRow])
def list_conversations(
    assigned: Optional[str] = Query(
        None,
        description="unassigned, me, or a user id. Omit for every thread.",
    ),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    The threads, newest first, with who is carrying each one.

    ``assigned`` is the filter the inbox needs: unassigned is its own state, and
    ``me`` is the one every member asks for.
    """
    query = db.query(Conversation).filter(Conversation.tenant_id == current_user.tenant_id)

    if assigned == "unassigned":
        query = query.filter(Conversation.assigned_user_id.is_(None))
    elif assigned == "me":
        query = query.filter(Conversation.assigned_user_id == current_user.id)
    elif assigned is not None:
        try:
            wanted = int(assigned)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="assigned must be unassigned, me, or a user id",
            )
        query = query.filter(Conversation.assigned_user_id == wanted)

    rows = (
        query.order_by(Conversation.last_message_at.desc().nullslast())
        .offset(skip)
        .limit(limit)
        .all()
    )

    names = dict(
        db.query(User.id, User.name)
        .filter(User.tenant_id == current_user.tenant_id, User.id.in_([r.assigned_user_id for r in rows if r.assigned_user_id]))
        .all()
    ) if any(r.assigned_user_id for r in rows) else {}

    # One lookup for the page rather than one per thread, so fifty threads cost
    # one query and two lists of the same numbers cannot disagree about who they
    # are.
    identities = contact_identity.identities_for(
        db, current_user.tenant_id, [row.customer_number for row in rows]
    )

    return [
        ConversationRow(
            id=row.id,
            customer_number=row.customer_number,
            last_message_at=row.last_message_at,
            assigned_user_id=row.assigned_user_id,
            assigned_user_name=names.get(row.assigned_user_id),
            contact_id=(contact_identity.identity_of(identities, row.customer_number) or (None, None))[0],
            contact_name=(contact_identity.identity_of(identities, row.customer_number) or (None, None))[1],
        )
        for row in rows
    ]


@router.get("/assignees", response_model=List[AssigneeRow])
def list_assignees(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """The people a thread may be given to. A viewer is not among them."""
    return [
        AssigneeRow(
            id=user.id,
            name=user.name,
            email=user.email,
            role=user.role.name if user.role else None,
        )
        for user in assignment.assignable_members(db, current_user.tenant_id)
    ]


@router.post("/conversations/{cid}/assign", response_model=ConversationRow)
def assign_conversation(
    cid: int,
    payload: AssignIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Give a thread to someone, or clear it with a null user_id.

    A thread in another workspace and a thread that does not exist answer the
    same 404, so the route cannot be used to learn which ids are real. A target
    user outside the workspace answers 404 for the same reason; a viewer answers
    422, because they cannot answer the customer.
    """
    conversation = (
        db.query(Conversation)
        .filter(Conversation.id == cid, Conversation.tenant_id == current_user.tenant_id)
        .first()
    )
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    if payload.user_id is not None:
        target = (
            db.query(User)
            .filter(User.id == payload.user_id, User.tenant_id == current_user.tenant_id)
            .first()
        )
        if target is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        role = target.role.name if target.role else None
        if role == ROLE_VIEWER or role not in assignment.ASSIGNABLE_ROLES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A viewer cannot be assigned a conversation",
            )

    previous_user_id = conversation.assigned_user_id
    conversation.assigned_user_id = payload.user_id
    db.add(conversation)
    db.commit()
    db.refresh(conversation)

    # Only a change of owner is news, and never to the person who made the
    # change: re-saving the same owner, or claiming a thread yourself, tells
    # nobody anything they did not just do. Clearing the owner tells nobody
    # either. Written after the commit, on its own session, so a bell that
    # cannot be rung never fails the assignment.
    if (
        payload.user_id is not None
        and payload.user_id != previous_user_id
        and payload.user_id != current_user.id
    ):
        assignment.notify_assignee(
            tenant_id=current_user.tenant_id,
            user_id=payload.user_id,
            conversation=conversation,
            automatic=False,
        )

    name = None
    if conversation.assigned_user_id is not None:
        name = (
            db.query(User.name)
            .filter(User.id == conversation.assigned_user_id)
            .scalar()
        )

    return ConversationRow(
        id=conversation.id,
        customer_number=conversation.customer_number,
        last_message_at=conversation.last_message_at,
        assigned_user_id=conversation.assigned_user_id,
        assigned_user_name=name,
    )


def _phone_key(value: Optional[str]) -> str:
    """One spelling of the number: see app.core.phones.canonical_phone."""
    return normalise_phone(value) or ""


@router.get("/conversations/{cid}/invoices", response_model=List[SendableInvoice])
def list_invoices_for_thread(
    cid: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    The invoices that can be sent into this thread.

    Sending is a member action and the list carries amounts, so this needs a
    member rather than the viewer the thread list allows. The customer is
    matched on the phone number, digits only, the same way the follow-up queue
    matches a thread to a contact - a number written with spaces is the same
    person.
    """
    conversation = (
        db.query(Conversation)
        .filter(Conversation.id == cid, Conversation.tenant_id == current_user.tenant_id)
        .first()
    )
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    number = _phone_key(conversation.customer_number)
    if not number:
        return []

    contact_ids = [
        contact.id
        for contact in db.query(Contact).filter(Contact.tenant_id == current_user.tenant_id).all()
        if _phone_key(contact.phone) == number
    ]
    if not contact_ids:
        return []

    invoices = (
        db.query(Invoice)
        .filter(
            Invoice.tenant_id == current_user.tenant_id,
            Invoice.contact_id.in_(contact_ids),
            Invoice.invoice_number.isnot(None),
            Invoice.cancelled_at.is_(None),
        )
        .order_by(Invoice.due_date.desc().nullslast())
        .all()
    )
    return [
        SendableInvoice(
            id=invoice.id,
            invoice_number=invoice.invoice_number,
            status=invoice.status,
            due_date=invoice.due_date,
            total_amount=str(invoice.total_amount) if invoice.total_amount is not None else None,
            currency=invoice.currency,
        )
        for invoice in invoices
    ]
