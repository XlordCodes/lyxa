# app/api/emailer.py
"""
Module: Emailer API
Context: Pod C - Email Integration

Queues emails for reliable background delivery.
Uses BulkService for proper layering and tenant isolation.
"""

import logging
from typing import Dict, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.errors import internal_error
from app.models import User
from app.models.bulk import EmailQueue
from app.core.permissions import require_member
from app.services.bulk_service import BulkService

from app.tasks.email_tasks import send_email_task

logger = logging.getLogger(__name__)

class EmailPayload(BaseModel):
    to_email: str
    subject: str
    template_name: str
    context: Optional[Dict] = {}

router = APIRouter()

def get_service(db: Session = Depends(get_db)) -> BulkService:
    return BulkService(db)

@router.post("/send-email")
def send_email_handler(
    data: EmailPayload, 
    service: BulkService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Queues an email for reliable background delivery via Celery.
    Persists request to DB with tenant_id for audit trail.
    """
    if not current_user.tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a valid tenant.")

    try:
        email_job = service.create_email_job(
            tenant_id=current_user.tenant_id,
            to_email=data.to_email,
            subject=data.subject,
            template_name=data.template_name,
            context=data.context,
        )
        send_email_task.delay(email_job.id)
        
        return {"status": "queued", "job_id": email_job.id}
        
    except Exception as e:
        # The job row may exist by now, but the worker was never asked to send
        # it, so the sentence promises only what is true.
        raise internal_error(
            "queue email",
            e,
            message="We could not queue that email. Nothing was sent.",
        )


@router.get("/queue/{job_id}")
def get_email_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    The outcome of one queued email, for the screen that sent it.

    Scoped to the caller's workspace: a job id from another workspace is a 404,
    not somebody else's recipient and failure reason.
    """
    if not current_user.tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a valid tenant.")

    job = (
        db.query(EmailQueue)
        .filter(EmailQueue.id == job_id, EmailQueue.tenant_id == current_user.tenant_id)
        .first()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Email not found")

    return {
        "id": job.id,
        "to_email": job.to_email,
        "status": job.status,
        "last_error": job.last_error,
        "attempts": job.attempts,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }
