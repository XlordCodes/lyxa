# app/api/bulk.py
"""
Module: Bulk Messaging API
Context: Pod C - Marketing & Broadcasts

Exposes endpoints to create and monitor broadcast campaigns.
Delegates logic to BulkService for performance and Celery for async execution.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session
from datetime import datetime, timezone

# --- Imports ---
from app.database import get_db
from app.models.auth import User
from app.schemas.bulk import (
    BulkJobCreate,
    BulkJobResponse,
    BulkJobStatus,
    SendAllowanceResponse,
)
from app.core.permissions import require_member, require_viewer
from app.api.pagination import set_total
from app.services import send_quota
from app.services.bulk_service import BulkService

logger = logging.getLogger(__name__)

# Import the Celery tasks
from app.tasks.whatsapp_tasks import process_bulk_whatsapp_job
from app.tasks.email_tasks import send_email_task, process_bulk_email_job

router = APIRouter()

def get_service(db: Session = Depends(get_db)) -> BulkService:
    """The bulk service, built on this request's session."""
    return BulkService(db)

@router.get("/quota", response_model=SendAllowanceResponse)
def send_allowance(
    current_user: User = Depends(require_viewer()),
):
    """
    What is left of this workspace's day.

    Read before a campaign is built rather than only when one is refused: the
    number is the same one the refusal uses, so the bar and the sentence can
    never disagree.
    """
    return send_quota.allowance(current_user.tenant_id)


@router.post("/jobs", response_model=BulkJobResponse, status_code=status.HTTP_201_CREATED)
def create_bulk_job(
    job_request: BulkJobCreate, 
    service: BulkService = Depends(get_service),
    current_user: User = Depends(require_member())
):
    """
    Creates a bulk messaging job record.
    Enforces authentication and assigns the job to the user's tenant.
    
    If 'scheduled_at' is in the past or null, the job triggers immediately.
    If in the future, it is saved as 'scheduled' (to be picked up by Celery Beat).
    """
    initial_status = "queued"
    target_time = job_request.scheduled_at

    if target_time:
        now = datetime.now(timezone.utc)
        if target_time.tzinfo is None:
            target_time = target_time.replace(tzinfo=timezone.utc)
        if target_time > now:
            initial_status = "scheduled"
        else:
            target_time = None 

    channel = getattr(job_request, "channel", "whatsapp") or "whatsapp"
    emails = getattr(job_request, "emails", []) or []
    email_subject = getattr(job_request, "email_subject", "") or ""
    email_body = getattr(job_request, "email_body", "") or ""

    new_job = service.create_job(
        tenant_id=current_user.tenant_id,
        channel=channel,
        template_name=job_request.template_name,
        language_code=job_request.language_code,
        components=getattr(job_request, "components", []),
        numbers=job_request.numbers,
        emails=emails,
        email_subject=email_subject,
        email_body=email_body,
        scheduled_at=target_time,
        status=initial_status,
        # Who launched it, so the notification when it stops reaches them.
        created_by=current_user.id,
    )

    if new_job.status == "queued":
        # The rows are committed before this line, so a publish that fails used
        # to leave a job and its messages behind with nothing to run them: a 500
        # the person could retry, which made a second job, while the first sat
        # queued forever. The queue is what makes the rows mean anything, so a
        # failed publish takes the rows with it and says nothing was queued.
        try:
            if channel == "email":
                process_bulk_email_job.delay(new_job.id)
            else:
                process_bulk_whatsapp_job.delay(new_job.id)
        except Exception as exc:  # noqa: BLE001 - any publish failure is the same failure
            logger.error(
                "Bulk job %s could not be published; discarding it: %s", new_job.id, exc
            )
            service.discard_job(new_job.id)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "The campaign was not started because the queue is unavailable. "
                    "Nothing was saved, so it is safe to try again."
                ),
            )

    return new_job

@router.get("/jobs", response_model=list[BulkJobResponse])
def list_bulk_jobs(
    response: Response,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=1000),
    service: BulkService = Depends(get_service),
    current_user: User = Depends(require_viewer())
):
    """
    List all bulk jobs for the current tenant.
    Enforces tenant isolation via service layer.
    """
    set_total(response, service.count_jobs(tenant_id=current_user.tenant_id))
    return service.list_jobs(
        tenant_id=current_user.tenant_id,
        skip=skip,
        limit=limit
    )

@router.get("/jobs/{job_id}", response_model=BulkJobStatus)
def get_job_status(
    job_id: int, 
    service: BulkService = Depends(get_service),
    current_user: User = Depends(require_viewer())
):
    """
    Get the status and message details of a bulk job.
    Enforces tenant isolation via service layer.
    """
    job = service.get_job_status(
        tenant_id=current_user.tenant_id,
        job_id=job_id
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    
    return job
