# app/api/privacy.py
"""
Erasure of one customer's message history.

A tenant's customers have erasure rights under India's DPDP Act. This is the
route that meets them: admin only, tenant scoped, and it writes an audit log
entry so the tenant can show the erasure happened.

What it deletes and what it leaves is documented on ErasureService. The short
version: the messages, their conversation, the receipts and the vectors go, the
AI's suggested replies have their text blanked, and the contact record and the
deals and invoices that point at it stay, because those are the business's records of its own work and
deleting a contact has consequences across the CRM that the operator should
choose deliberately (``DELETE /contacts/{id}`` already does that step).
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.permissions import require_admin
from app.models.auth import User
from app.services.audit_service import AuditService
from app.services.erasure_service import ErasureService

router = APIRouter()


@router.delete("/customers/{contact_id}")
def erase_customer(
    contact_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Erase every message this workspace holds for one customer.

    Answers with the number of rows removed from each table, and the number of
    suggested replies whose text was blanked. A second call
    removes nothing and says so, which is what an operator retrying a failed
    request needs to see.
    """
    service = ErasureService(db)
    try:
        result = service.erase_customer(current_user.tenant_id, contact_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Contact not found",
        )

    AuditService(db).log_event(
        actor_id=current_user.id,
        entity="Contact",
        entity_id=contact_id,
        action="erase_messages",
        changes={},
        meta={
            "reason": "customer erasure request",
            "removed": result.as_dict(),
        },
        tenant_id=current_user.tenant_id,
    )

    return {
        "status": "erased",
        "contact_id": result.contact_id,
        "phone": result.phone,
        "removed": result.as_dict(),
    }
