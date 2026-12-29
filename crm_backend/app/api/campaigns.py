# app/api/campaigns.py
"""
Module: Campaigns API
Context: Campaigns

Segments and campaigns, for the screen that builds them.

Every route here is behind the campaigns module, so a workspace that has
switched campaigns off answers 404 rather than offering a form that cannot send.
Reading is open to every role (a viewer should be able to see what went out);
building, previewing a send and deleting a segment are member actions.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.permissions import require_member, require_viewer
from app.core.reauth import CONFIRM_HEADER, require_password
from app.database import get_db
from app.models import User
from app.services.campaigns import CampaignError, CampaignNotFound, CampaignService
from app.services.personalisation import PersonalisationError
from app.services.segments import FIELDS, SegmentError, SegmentNotFound, SegmentService, describe_definition

logger = logging.getLogger(__name__)

router = APIRouter()


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class SegmentIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    definition: Dict[str, Any]


class SegmentOut(BaseModel):
    id: int
    name: str
    definition: Dict[str, Any]
    described: str
    created_at: datetime


class SegmentFieldOut(BaseModel):
    name: str
    label: str
    type: str
    ops: List[str]


class SegmentFieldsOut(BaseModel):
    fields: List[SegmentFieldOut]
    matches: List[str]


class SkippedOut(BaseModel):
    contact_id: int
    name: Optional[str] = None
    reason: str


class SampleOut(BaseModel):
    contact_id: int
    name: Optional[str] = None
    values: List[str] = Field(default_factory=list)
    missing: Optional[str] = None
    text: Optional[str] = None


class SegmentPreviewOut(BaseModel):
    matched: int
    eligible: int
    skipped: List[SkippedOut] = Field(default_factory=list)
    sample: List[SampleOut] = Field(default_factory=list)


class RecipientOut(BaseModel):
    """One row of the send, as the report reads it back."""

    to: str
    name: Optional[str] = None
    status: str
    reason: Optional[str] = None
    rendered: Optional[str] = None


class ReasonCountOut(BaseModel):
    reason: str
    count: int


class CampaignSegmentOut(BaseModel):
    id: int
    name: str
    definition: Dict[str, Any]


class CampaignSummaryOut(BaseModel):
    id: int
    name: str
    channel: str
    template_name: str
    language_code: str
    status: str
    scheduled_at: Optional[datetime] = None
    created_at: datetime
    completed_at: Optional[datetime] = None
    counts: Dict[str, int]


class CampaignDetailOut(CampaignSummaryOut):
    personalisation: List[str] = Field(default_factory=list)
    segment: Optional[CampaignSegmentOut] = None
    recipients: int
    reasons: List[ReasonCountOut] = Field(default_factory=list)
    delivered: List[RecipientOut] = Field(default_factory=list)
    delivered_total: int
    not_sent: List[RecipientOut] = Field(default_factory=list)
    not_sent_total: int


class ResendHeldOut(BaseModel):
    """What a second attempt at the stopped messages did, and the campaign after it."""

    requeued: int
    campaign: CampaignDetailOut


class SegmentPreviewIn(BaseModel):
    definition: Optional[Dict[str, Any]] = None
    segment_id: Optional[int] = None
    channel: str = "whatsapp"
    template_name: str = ""
    language_code: str = "en_US"
    personalisation: List[str] = Field(default_factory=list)


class CampaignIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    channel: str = "whatsapp"
    segment_id: int
    template_name: str
    language_code: str = "en_US"
    personalisation: List[str] = Field(default_factory=list)
    # Email only: the subject and body a campaign sends. WhatsApp uses the
    # approved template instead.
    email_subject: Optional[str] = None
    email_body: Optional[str] = None
    scheduled_at: Optional[datetime] = None


def _segment_out(row) -> SegmentOut:
    return SegmentOut(
        id=row.id,
        name=row.name,
        definition=row.definition,
        described=describe_definition(row.definition),
        created_at=row.created_at,
    )


def _error(exc: Exception) -> HTTPException:
    code = getattr(exc, "status_code", 400)
    return HTTPException(status_code=code, detail=str(exc))


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------


@router.get("/segments", response_model=List[SegmentOut])
def list_segments(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """Every stored segment in the workspace, by name."""
    return [_segment_out(row) for row in SegmentService(db).list(current_user.tenant_id)]


@router.get("/segments/fields", response_model=SegmentFieldsOut)
def segment_fields(current_user: User = Depends(require_viewer())):
    """
    The vocabulary the builder offers. Served rather than duplicated in the
    client, so the screen cannot offer a rule the resolver refuses.
    """
    return {
        "fields": [
            {"name": name, "label": spec["label"], "ops": list(spec["ops"]), "type": spec["type"]}
            for name, spec in FIELDS.items()
        ],
        "matches": ["all", "any"],
    }


@router.post("/segments", response_model=SegmentOut, status_code=status.HTTP_201_CREATED)
def create_segment(
    payload: SegmentIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Store a segment once its rules pass the vocabulary; a refusal carries its status."""
    try:
        row = SegmentService(db).create(
            current_user.tenant_id, payload.name, payload.definition, current_user.id
        )
    except SegmentError as exc:
        raise _error(exc)
    return _segment_out(row)


@router.delete("/segments/{segment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_segment(
    segment_id: int,
    confirm_password: Optional[str] = Header(None, alias=CONFIRM_HEADER),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Delete a saved segment. Undone by nothing, so the password is asked again."""
    require_password(current_user, confirm_password)
    try:
        SegmentService(db).delete(current_user.tenant_id, segment_id)
    except SegmentNotFound as exc:
        raise _error(exc)


@router.post("/segments/preview", response_model=SegmentPreviewOut)
def preview_segment(
    payload: SegmentPreviewIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Who this would reach, who it would not, and what the first few would read.

    The two numbers are the point: "matched" is who the rules name, "eligible"
    is who may actually be messaged. A campaign that reported only the first
    would look like it reached people it never contacted.
    """
    service = CampaignService(db)
    try:
        plan = service.plan(
            current_user.tenant_id,
            channel=payload.channel,
            segment_id=payload.segment_id,
            definition=payload.definition,
            template_name=payload.template_name,
            language=payload.language_code,
            tokens=payload.personalisation,
        )
    except (CampaignError, SegmentError, PersonalisationError) as exc:
        raise _error(exc)

    return {
        "matched": plan.matched,
        "eligible": plan.eligible,
        "skipped": plan.skipped,
        "sample": plan.sample,
    }


# ---------------------------------------------------------------------------
# Campaigns
# ---------------------------------------------------------------------------


@router.get("/campaigns", response_model=List[CampaignSummaryOut])
def list_campaigns(
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """The workspace's campaigns, newest first, a page at a time."""
    return CampaignService(db).list(current_user.tenant_id, skip=skip, limit=min(limit, 100))


@router.post("/campaigns", response_model=CampaignDetailOut, status_code=status.HTTP_201_CREATED)
def create_campaign(
    payload: CampaignIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Build a campaign and queue it.

    A future time makes it scheduled; the scheduler picks it up. Anything else
    starts now, which is what the person pressing the button expects.
    """
    target_time = payload.scheduled_at
    initial_status = "queued"
    if target_time:
        if target_time.tzinfo is None:
            target_time = target_time.replace(tzinfo=timezone.utc)
        if target_time > datetime.now(timezone.utc):
            initial_status = "scheduled"
        else:
            target_time = None

    service = CampaignService(db)
    try:
        job = service.create(
            current_user.tenant_id,
            name=payload.name,
            channel=payload.channel,
            segment_id=payload.segment_id,
            template_name=payload.template_name,
            language=payload.language_code,
            tokens=payload.personalisation,
            user_id=current_user.id,
            scheduled_at=target_time,
            status=initial_status,
            email_subject=payload.email_subject,
            email_body=payload.email_body,
        )
    except (CampaignError, SegmentError, PersonalisationError) as exc:
        raise _error(exc)

    if job.status == "queued":
        from app.tasks.whatsapp_tasks import process_bulk_whatsapp_job
        from app.tasks.email_tasks import process_bulk_email_job

        # The row is committed before the queue is asked, so a queue that is
        # down cannot take the campaign with it. Say so plainly instead of
        # failing with a 500 that hides a campaign already sitting in the list.
        try:
            if job.channel == "email":
                process_bulk_email_job.delay(job.id)
            else:
                process_bulk_whatsapp_job.delay(job.id)
        except Exception as exc:
            logger.error(
                "campaign %s could not be queued: %s", job.id, exc, exc_info=True
            )
            job.status = "failed"
            db.commit()
            from app.services import notifications

            notifications.notify(
                session=db,
                tenant_id=job.tenant_id,
                user_ids=[current_user.id],
                kind="campaign_failed",
                title=f"{job.name or f'Campaign #{job.id}'} could not be queued",
                body="The campaign was saved but the queue would not take it, so nothing was sent.",
                link="/campaigns",
                dedupe_key=f"campaign:{job.id}:failed",
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "queue_unavailable",
                    "message": (
                        f"Campaign {job.id} was saved but the queue could not be "
                        "reached, so nothing was sent. Send it again once the "
                        "queue is back."
                    ),
                    "campaign_id": job.id,
                },
            )

    return service.detail(current_user.tenant_id, job.id)


@router.post("/campaigns/{campaign_id}/resend-held", response_model=ResendHeldOut)
def resend_held(
    campaign_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Send the messages a per-minute limit stopped, on the campaign they belong to.

    A member action: it puts messages on people's phones, which is the same thing
    building a campaign does.
    """
    service = CampaignService(db)
    try:
        requeued = service.resend_held(current_user.tenant_id, campaign_id)
    except (CampaignError, SegmentError, PersonalisationError) as exc:
        raise _error(exc)

    return ResendHeldOut(
        requeued=requeued,
        campaign=service.detail(current_user.tenant_id, campaign_id),
    )


@router.get("/campaigns/{campaign_id}", response_model=CampaignDetailOut)
def campaign_detail(
    campaign_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """One campaign with its counts, its recent failures and a sample of what went out."""
    try:
        return CampaignService(db).detail(current_user.tenant_id, campaign_id)
    except CampaignNotFound as exc:
        raise _error(exc)
