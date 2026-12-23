# app/services/campaigns.py
"""
Module: Campaigns
Context: Campaigns

A campaign is a segment, a template, a personalisation, and the record of what
happened to every recipient.

Three decisions are made here rather than in a route:

- **A campaign cannot name a template Meta has not approved.** A single reply
  with a bad template fails for one person; a campaign with one fails for
  thousands, at once, and looks like a broken product to all of them. The check
  is the registry, not Meta, so it costs nothing and answers before the queue
  fills.
- **A recipient is skipped, not sent a hole.** Someone with no marketing consent
  and someone whose personalisation has a missing field are both recorded with
  the reason, so the campaign's report explains every address it did not reach.
- **The campaign keeps its shape.** The segment, the tokens and the template are
  stored on the job, so a campaign can be read back months later without the
  segment that built it still existing.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.phones import normalise_phone
from app.models.bulk import BulkJob, BulkMessage
from app.models.crm import Contact
from app.models.whatsapp_template import WhatsAppTemplate
from app.services.personalisation import (
    PersonalisationError,
    preview as render_preview,
    render,
    validate_tokens,
)
from app.services.segments import SegmentError, SegmentService

logger = logging.getLogger(__name__)

CHANNELS = ("whatsapp", "email")


class CampaignError(ValueError):
    status_code = 400

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class CampaignNotFound(CampaignError):
    status_code = 404


@dataclass
class CampaignPlan:
    """What a campaign would do, before it is created."""

    matched: int = 0
    eligible: int = 0
    skipped: List[Dict[str, Any]] = field(default_factory=list)
    sample: List[Dict[str, Any]] = field(default_factory=list)


def template_for_send(
    db: Session, tenant_id: int, name: str, language: str, *, channel: str
) -> Optional[WhatsAppTemplate]:
    """
    The registered template a campaign may use, or None for email.

    For WhatsApp, a campaign needs a row and it needs to be APPROVED: an
    unregistered name is a typo nobody catches until Meta refuses it a thousand
    times, and a pending or rejected one cannot be delivered at all.
    """
    if channel != "whatsapp":
        return None

    row = (
        db.query(WhatsAppTemplate)
        .filter(
            WhatsAppTemplate.tenant_id == tenant_id,
            WhatsAppTemplate.name == name,
            WhatsAppTemplate.language == language,
        )
        .first()
    )
    if row is None:
        # A name that exists in other languages is the common case here: saying
        # "not a template in this workspace" when it plainly is one sends the
        # person looking for a typo that is not there.
        languages = [
            other.language
            for other in db.query(WhatsAppTemplate)
            .filter(
                WhatsAppTemplate.tenant_id == tenant_id,
                WhatsAppTemplate.name == name,
            )
            .all()
        ]
        if languages:
            raise CampaignError(
                f"'{name}' has no {language} version in this workspace. It exists in "
                f"{', '.join(sorted(languages))}. Pick one of those, or submit the {language} "
                "version on the Templates screen and wait for Meta to approve it."
            )
        raise CampaignError(
            f"'{name}' is not a template in this workspace. Write it on the Templates screen and "
            "wait for Meta to approve it before sending a campaign with it."
        )
    if row.status != "APPROVED":
        reason = row.rejection_reason or "Meta has not approved it yet."
        raise CampaignError(
            f"Template '{row.name}' is {row.status}, so WhatsApp will not deliver a campaign using it. {reason}"
        )
    return row


#: What a campaign reads as when its row does not say. These columns are
#: nullable and the defaults that fill them belong to the ORM, which only
#: applies them to a row written through it: a campaign that arrived by import,
#: or from before a default existed, holds NULL in them.
DEFAULT_CHANNEL = "whatsapp"
DEFAULT_LANGUAGE = "en_US"
DEFAULT_STATUS = "queued"

#: What a count is filed under when the row itself does not say.
UNKNOWN = "unknown"


def _job_fields(job: BulkJob) -> Dict[str, Any]:
    """A campaign's own fields, as they read.

    Each of these is nullable in ``bulk_jobs`` and non-optional in the response
    model, so one row holding NULL answered 500 for the whole board instead of
    showing one odd campaign. The fallbacks are the values the product writes
    when it creates a campaign, so a reader sees what it would have seen had the
    row been written here.
    """
    return {
        "name": job.name or job.template_name,
        "channel": job.channel or DEFAULT_CHANNEL,
        "template_name": job.template_name,
        "language_code": job.language_code or DEFAULT_LANGUAGE,
        "status": job.status or DEFAULT_STATUS,
    }


class CampaignService:
    def __init__(self, db: Session):
        """One service per request, on this session, with its segment resolver."""
        self.db = db
        self.segments = SegmentService(db)

    # --- planning ----------------------------------------------------------

    def plan(
        self,
        tenant_id: int,
        *,
        channel: str,
        segment_id: Optional[int] = None,
        definition: Optional[Dict[str, Any]] = None,
        template_name: str = "",
        language: str = "en_US",
        tokens: Optional[List[str]] = None,
        sample_size: int = 3,
    ) -> CampaignPlan:
        """
        Who the campaign would reach and what it would send, before it exists.

        The answer carries the matched and eligible counts, the skipped people
        with their reasons, and a sample of the rendered message, which is what
        the confirmation screen shows before somebody presses the button.
        """
        if channel not in CHANNELS:
            raise CampaignError(f"Channel is one of: {', '.join(CHANNELS)}.")

        if segment_id is not None:
            definition = self.segments.get(tenant_id, segment_id).definition
        if definition is None:
            raise CampaignError("A campaign needs a segment.")

        cleaned_tokens = validate_tokens(tokens)
        template_for_send(self.db, tenant_id, template_name, language, channel=channel)

        resolution = self.segments.resolve(tenant_id, definition, channel)

        plan = CampaignPlan(matched=resolution.matched_count)
        for contact, reason in resolution.skipped:
            plan.skipped.append({"contact_id": contact.id, "name": contact.name, "reason": reason})

        template_text = None
        if channel == "whatsapp" and template_name:
            row = (
                self.db.query(WhatsAppTemplate)
                .filter(
                    WhatsAppTemplate.tenant_id == tenant_id,
                    WhatsAppTemplate.name == template_name,
                    WhatsAppTemplate.language == language,
                )
                .first()
            )
            if row is not None:
                for component in row.components or []:
                    if str(component.get("type", "")).upper() == "BODY":
                        template_text = component.get("text")

        for contact in resolution.eligible:
            rendered = render(contact, cleaned_tokens)
            if not rendered.ok:
                plan.skipped.append(
                    {
                        "contact_id": contact.id,
                        "name": contact.name,
                        "reason": f"no value for {{{rendered.missing}}} and no fallback",
                    }
                )
                continue
            plan.eligible += 1
            if len(plan.sample) < sample_size:
                plan.sample.append(render_preview(contact, cleaned_tokens, template_text))

        return plan

    # --- creating ----------------------------------------------------------

    def create(
        self,
        tenant_id: int,
        *,
        name: str,
        channel: str,
        segment_id: Optional[int],
        template_name: str,
        language: str,
        tokens: Optional[List[str]],
        user_id: Optional[int] = None,
        scheduled_at: Optional[datetime] = None,
        status: str = "queued",
        email_subject: Optional[str] = None,
        email_body: Optional[str] = None,
    ) -> BulkJob:
        """
        Create the campaign, its shape and one message row per recipient.

        The plan is taken first, so a campaign whose template or segment cannot
        be used is refused before anything is written. The segment, the tokens
        and the template are stored on the job rather than read back from the
        segment, so the campaign still explains itself after the segment changes.
        """
        name = (name or "").strip()
        if not name:
            raise CampaignError("A campaign needs a name.")
        if len(name) > 160:
            raise CampaignError("A campaign name is at most 160 characters.")

        plan = self.plan(
            tenant_id,
            channel=channel,
            segment_id=segment_id,
            template_name=template_name,
            language=language,
            tokens=tokens,
        )

        segment = self.segments.get(tenant_id, segment_id) if segment_id is not None else None
        definition = segment.definition if segment else None
        if definition is None:
            raise CampaignError("A campaign needs a segment.")
        resolution = self.segments.resolve(tenant_id, definition, channel)

        job = BulkJob(
            tenant_id=tenant_id,
            channel=channel,
            # Who launched it: the notification when it stops is theirs.
            created_by=user_id,
            name=name,
            segment_id=segment.id if segment else None,
            template_name=template_name,
            language_code=language,
            personalisation=validate_tokens(tokens),
            components=[],
            email_subject=email_subject,
            email_body=email_body,
            status=status,
            scheduled_at=scheduled_at,
        )
        self.db.add(job)
        self.db.flush()

        rows: List[BulkMessage] = []
        for contact in resolution.eligible:
            target = contact.email if channel == "email" else normalise_phone(contact.phone)
            if not target:
                continue
            rendered = render(contact, validate_tokens(tokens))
            if not rendered.ok:
                rows.append(
                    BulkMessage(
                        job_id=job.id,
                        tenant_id=tenant_id,
                        to_number=target,
                        contact_id=contact.id,
                        status="skipped",
                        last_error=f"no value for {{{rendered.missing}}} and no fallback",
                    )
                )
                continue
            rows.append(
                BulkMessage(
                    job_id=job.id,
                    tenant_id=tenant_id,
                    to_number=target,
                    contact_id=contact.id,
                    status="pending",
                )
            )

        # The people who were not eligible are recorded too, so the campaign's
        # report can account for every contact the segment matched. A contact
        # with no address on this channel still gets a row: they are the person
        # the report has to explain, and the name comes from contact_id.
        for contact, reason in resolution.skipped:
            target = contact.email if channel == "email" else normalise_phone(contact.phone)
            rows.append(
                BulkMessage(
                    job_id=job.id,
                    tenant_id=tenant_id,
                    to_number=target or "",
                    contact_id=contact.id,
                    status="skipped",
                    last_error=reason,
                )
            )

        if rows:
            self.db.bulk_save_objects(rows)

        self.db.commit()
        self.db.refresh(job)

        logger.info(
            "Campaign %s (job %s) for workspace %s: %s eligible of %s matched",
            name, job.id, tenant_id, plan.eligible, plan.matched,
        )
        return job

    # --- reading -----------------------------------------------------------

    def counts(self, tenant_id: int, job_id: int) -> Dict[str, int]:
        """How many messages are in each state, with an unset state counted as unknown."""
        rows = (
            self.db.query(BulkMessage.status, func.count(BulkMessage.id))
            .join(BulkJob, BulkMessage.job_id == BulkJob.id)
            .filter(BulkJob.id == job_id, BulkJob.tenant_id == tenant_id)
            .group_by(BulkMessage.status)
            .all()
        )
        # A message row whose status is NULL is a send that never recorded a
        # state. Filing it under "pending" would claim a queue it is not in, and
        # dropping it would make the counts disagree with the report's own
        # recipient count, so it is counted as unknown.
        return {(status or UNKNOWN): count for status, count in rows}

    def list(self, tenant_id: int, skip: int = 0, limit: int = 50) -> List[Dict[str, Any]]:
        """The workspace's campaigns, newest first, in the shape the list draws."""
        jobs = (
            self.db.query(BulkJob)
            .filter(BulkJob.tenant_id == tenant_id)
            .order_by(BulkJob.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )
        out = []
        for job in jobs:
            out.append(
                {
                    "id": job.id,
                    **_job_fields(job),
                    "scheduled_at": job.scheduled_at,
                    "created_at": job.created_at,
                    "completed_at": job.completed_at,
                    "counts": self.counts(tenant_id, job.id),
                }
            )
        return out

    def detail(
        self,
        tenant_id: int,
        job_id: int,
        failure_limit: int = 25,
        delivered_limit: int = 10,
    ) -> Dict[str, Any]:
        """
        One campaign with its counts, its recent failures and a sample of what went out.

        The limits are the caller's because the screen shows a page of each; the
        counts themselves are always for the whole campaign.
        """
        job = (
            self.db.query(BulkJob)
            .filter(BulkJob.id == job_id, BulkJob.tenant_id == tenant_id)
            .first()
        )
        if job is None:
            raise CampaignNotFound("Campaign not found")

        from app.models.segment import Segment

        segment_row = (
            self.db.query(Segment)
            .filter(Segment.id == job.segment_id, Segment.tenant_id == tenant_id)
            .first()
            if job.segment_id
            else None
        )

        # Every number in the report comes from the rows the send wrote, not
        # from the plan that built them: the plan says who should have got it,
        # the rows say what happened.
        counts = self.counts(tenant_id, job.id)
        rows = (
            self.db.query(BulkMessage, Contact.name)
            .outerjoin(Contact, Contact.id == BulkMessage.contact_id)
            .filter(BulkMessage.job_id == job.id)
            .order_by(BulkMessage.id)
            .all()
        )

        def row_view(row: BulkMessage, name: Optional[str]) -> Dict[str, Any]:
            return {
                "to": row.to_number,
                "name": name,
                "status": row.status,
                "reason": row.last_error,
                "rendered": row.rendered,
            }

        delivered = [row_view(row, name) for row, name in rows if row.status == "sent"]
        # Held is a third way a message does not go out: the per-contact limit
        # refused it and the worker stopped rather than flooding one phone. It
        # belongs in the same list as a skip and a failure, because the person
        # reading this needs to see every message that did not reach anybody.
        not_sent = [
            row_view(row, name)
            for row, name in rows
            if row.status in ("skipped", "failed", "held")
        ]

        reasons: Dict[str, int] = {}
        for row in not_sent:
            key = row["reason"] or row["status"]
            reasons[key] = reasons.get(key, 0) + 1

        return {
            "id": job.id,
            **_job_fields(job),
            "personalisation": job.personalisation or [],
            "segment": (
                {"id": segment_row.id, "name": segment_row.name, "definition": segment_row.definition}
                if segment_row
                else None
            ),
            "scheduled_at": job.scheduled_at,
            "created_at": job.created_at,
            "completed_at": job.completed_at,
            "counts": counts,
            "recipients": len(rows),
            "reasons": [
                {"reason": reason, "count": count}
                for reason, count in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))
            ],
            "delivered": delivered[:delivered_limit],
            "delivered_total": len(delivered),
            "not_sent": not_sent[:failure_limit],
            "not_sent_total": len(not_sent),
        }
