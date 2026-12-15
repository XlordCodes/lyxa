# app/api/dunning.py
"""
The dunning switch and the preview, on one route.

A workspace turns reminders on only after it has seen what would go out, so the
two belong together: ``GET`` answers "what would go out today" using the same
``plan()`` the sender uses, and ``PATCH`` turns it on or off. A screen that
computed its own idea of the list would eventually disagree with the sender, and
the disagreement would be discovered by a customer.

Reading is a member's, not a viewer's: the list carries what each customer owes.
Turning it on is a member's too - it does not change who receives a message until
the sweep runs, and the sweep is the thing the workspace is agreeing to.
"""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.permissions import require_member
from app.database import get_db
from app.models.auth import User
from app.models.tenant import Tenant
from app.services import dunning
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)

router = APIRouter()


class PlannedReminderOut(BaseModel):
    invoice_id: int
    invoice_number: Optional[str] = None
    contact_id: int
    contact_name: Optional[str] = None
    to_email: str
    step: int
    days_from_due: int
    due_on: str
    outstanding: str
    currency: Optional[str] = None
    #: The subject and body as the customer reads them, from the same function
    #: the sender uses. A preview that summarises instead of rendering is a
    #: preview nobody can judge.
    subject: str
    body: str


class DunningOut(BaseModel):
    enabled: bool
    planned: List[PlannedReminderOut]


class DunningIn(BaseModel):
    enabled: bool


@router.get("/dunning", response_model=DunningOut)
def read_dunning(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Whether reminders are on, and what the next sweep would send.

    The preview is computed by the same function the sender uses, so what this
    answers is what will happen, not what the screen thinks will happen.
    """
    from app.services.invoice_reminder_email import render_preview

    tenant = db.query(Tenant).filter(Tenant.id == current_user.tenant_id).first()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

    planned = []
    for item in dunning.plan(db, current_user.tenant_id, datetime.now(timezone.utc)):
        preview = render_preview(db, current_user.tenant_id, item)
        planned.append(
            PlannedReminderOut(
                invoice_id=item.invoice.id,
                invoice_number=item.invoice.invoice_number,
                contact_id=item.contact.id,
                contact_name=item.contact.name,
                to_email=item.to_email,
                step=item.step,
                days_from_due=item.days_from_due,
                due_on=item.due_on.isoformat(),
                outstanding=str(item.outstanding),
                currency=item.invoice.currency,
                subject=preview["subject"],
                body=preview["body"],
            )
        )
    return DunningOut(enabled=bool(tenant.dunning_enabled), planned=planned)


class ChaseIn(BaseModel):
    stopped: bool


@router.post("/invoices/{invoice_id}/chase", response_model=DunningOut)
def set_chase(
    invoice_id: int,
    payload: ChaseIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Stop chasing one invoice, or start again.

    The reminder is a default, not a rule: a customer in a payment plan or a bill
    being argued about must not keep receiving letters, and the person who knows
    that is the one looking at the row.
    """
    from app.models.finance import Invoice

    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.tenant_id == current_user.tenant_id)
        .first()
    )
    if invoice is None:
        # Another workspace's id and a made-up id answer the same way.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")

    was_stopped = invoice.chase_stopped_at is not None
    if payload.stopped and not was_stopped:
        invoice.chase_stopped_at = datetime.now(timezone.utc)
    elif not payload.stopped and was_stopped:
        invoice.chase_stopped_at = None
    if was_stopped != payload.stopped:
        AuditService(db).log_event(
            actor_id=current_user.id,
            entity="Invoice",
            entity_id=invoice.id,
            action="chase_stopped" if payload.stopped else "chase_resumed",
            changes={"stopped": {"old": was_stopped, "new": payload.stopped}},
            tenant_id=current_user.tenant_id,
        )
        db.commit()
    return read_dunning(db=db, current_user=current_user)


@router.patch("/dunning", response_model=DunningOut)
def set_dunning(
    payload: DunningIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Turn reminders on or off for this workspace, and say so in the audit trail."""
    tenant = db.query(Tenant).filter(Tenant.id == current_user.tenant_id).first()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

    before = bool(tenant.dunning_enabled)
    if before != payload.enabled:
        tenant.dunning_enabled = payload.enabled
        AuditService(db).log_event(
            actor_id=current_user.id,
            entity="Tenant",
            entity_id=tenant.id,
            action="dunning_enabled" if payload.enabled else "dunning_disabled",
            changes={"enabled": {"old": before, "new": payload.enabled}},
            tenant_id=current_user.tenant_id,
        )
        db.commit()
        logger.info(
            "dunning switched", extra={"tenant_id": tenant.id, "enabled": payload.enabled}
        )
    return read_dunning(db=db, current_user=current_user)
