# app/services/bulk_service.py
"""
Module: Bulk Messaging Service
Context: Pod C - Marketing & Broadcasts

Manages the lifecycle of high-volume broadcast jobs.
Integrates with the WhatsApp Client for transmission and maintains
detailed audit logs of delivery status.
"""

import time
import logging
from typing import List, Optional
from datetime import datetime, timedelta, timezone
from sqlalchemy import update
from sqlalchemy.orm import Session
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError

from app.models.bulk import BulkJob, BulkMessage, EmailQueue
# Import Unified Client
from app.integrations.whatsapp_client import whatsapp_client
from app.services import send_quota, send_throttle
from app.services.channel_credentials import whatsapp_credentials

logger = logging.getLogger(__name__)

def failure_reason(exc: Exception) -> str:
    """
    A sentence for the person reading the campaign row, the exception for the log.

    A provider exception's text carries SDK internals, request URLs and
    sometimes credentials. That belongs in the log against the job id, not in a
    table someone scans at the end of the day. Development keeps the raw text,
    because there it is the only reader who can use it.
    """
    from app.core.config import settings

    if settings.ENVIRONMENT == "development":
        return str(exc)
    return (
        "The provider rejected this message. Check the workspace's sending "
        "credentials, then resend."
    )


def _claim(db, job_id: int, limit: int = 50):
    """
    Take up to `limit` pending messages for this worker, and nobody else.

    One conditional UPDATE that returns the rows it changed. Two workers on the
    same job cannot both take the same row: the second one's WHERE no longer
    matches it, so a retried or doubled job sends each message once. Reading the
    batch first and marking it after would leave that window open, which is how
    a retry sends a campaign twice.
    """
    from app.models.bulk import BulkMessage

    candidate_ids = [
        row[0]
        for row in db.query(BulkMessage.id)
        .filter(BulkMessage.job_id == job_id, BulkMessage.status == "pending")
        .order_by(BulkMessage.id)
        .limit(limit)
        .all()
    ]
    if not candidate_ids:
        return []

    claimed_ids = [
        row[0]
        for row in db.execute(
            update(BulkMessage)
            .where(BulkMessage.id.in_(candidate_ids), BulkMessage.status == "pending")
            .values(status="sending")
            .returning(BulkMessage.id)
        ).all()
    ]
    db.commit()
    if not claimed_ids:
        return []
    return db.query(BulkMessage).filter(BulkMessage.id.in_(claimed_ids)).all()


def _release(db, job_id: int) -> int:
    """
    Put this job's claimed-but-unfinished messages back in the queue.

    Called when a worker stops before it has sent them - a crash, a database
    error, or the end of a run - so a message is delayed rather than lost. It
    counts rows, which makes it testable and lets the caller log what came back.
    """
    from app.models.bulk import BulkMessage

    released = (
        db.query(BulkMessage)
        .filter(BulkMessage.job_id == job_id, BulkMessage.status == "sending")
        .update({"status": "pending"}, synchronize_session=False)
    )
    db.commit()
    return released



def one_row_per_number(numbers: List[str]) -> List[str]:
    """
    Each number once, in the order it first appeared, compared in canonical form.

    "+91 90000 00001" and "+919000000001" are the same phone, so they are the
    same person and one message. The raw spelling is what gets stored and sent -
    the provider accepts both - because rewriting the list somebody pasted would
    make the campaign report unrecognisable to them.
    """
    from app.core.phones import normalise_phone

    seen = set()
    unique: List[str] = []
    for raw in numbers or []:
        key = normalise_phone(raw) or (raw or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(raw)
    return unique



def _wait_for_the_throttle(tenant_id: int, message) -> bool:
    """
    One message's turn against the per-contact limit.

    True means send it. False means it was held: the row keeps the sentence the
    throttle refused with, so the campaign report reads "this number had already
    had its ten this minute" instead of a person's message vanishing.
    """
    from fastapi import HTTPException

    for attempt in (1, 2):
        try:
            send_throttle.check(tenant_id, message.to_number)
            return True
        except HTTPException as refusal:
            wait = 0
            if attempt == 1:
                try:
                    wait = int(refusal.headers.get("Retry-After", "0"))
                except (TypeError, ValueError):
                    wait = 0
            if wait > 0:
                # A campaign is a queue: the window resets in seconds, and
                # waiting is what a person would do rather than skipping.
                time.sleep(min(wait, 60))
                continue
            message.status = "held"
            message.last_error = str(refusal.detail)
            logger.info(
                "Job message %s held for %s: %s",
                message.id,
                message.to_number,
                refusal.detail,
            )
            return False
    return False


class BulkService:
    """
    Service for handling high-volume messaging campaigns.
    Designed to be resilient to crashes and compliant with rate limits.
    """
    def __init__(self, db: Session):
        self.db = db

    def create_job(
        self, 
        tenant_id: int, 
        channel: str,
        template_name: str, 
        language_code: str, 
        components: Optional[List[dict]], 
        numbers: List[str],
        emails: List[str],
        email_subject: Optional[str] = None,
        email_body: Optional[str] = None,
        scheduled_at: Optional[datetime] = None,
        status: str = "queued",
        created_by: Optional[int] = None,
    ) -> BulkJob:
        """
        Creates a new bulk job and queues messages using high-performance Batch Insert.
        """
        # One person is one message. The same number pasted twenty times is a
        # data-entry accident, not twenty messages: it spends twenty of the
        # day's allowance, puts twenty copies on one phone, and hands Meta
        # twenty identical sends from one number in a minute - the pattern its
        # spam signals are built to catch. Done before the allowance check, so a
        # campaign is measured by who it reaches rather than by how many times
        # somebody's number was in the list.
        targets = numbers if channel == "whatsapp" else emails
        if channel == "whatsapp":
            targets = one_row_per_number(numbers)

        # The day's allowance, taken before anything is written. This reserves
        # rather than reads: two campaigns created at the same moment used to
        # both find room in the same number and both be accepted, and the quota
        # screen said used 0 because nothing had been sent yet. Queued counts as
        # used from here, and a job that fails to write gives its reservation
        # back.
        reserved = 0
        if channel == "whatsapp":
            send_quota.reserve(tenant_id, len(targets))
            reserved = len(targets)

        try:
            # 1. Create the Job Parent
            job = BulkJob(
                tenant_id=tenant_id,
                channel=channel,
                created_by=created_by,
                template_name=template_name,
                language_code=language_code,
                components=components,
                email_subject=email_subject,
                email_body=email_body,
                status=status,              
                scheduled_at=scheduled_at,
                # The status and the time it was set, in one row and one commit:
                # "queued" is only meaningful with a since.
                queued_at=datetime.now(timezone.utc) if status == "queued" else None,
            )
            self.db.add(job)
            self.db.flush() # Flush to generate the job.id required for child messages

            # 2. Performance Optimization: Bulk Insert
            bulk_messages = [
                BulkMessage(
                    job_id=job.id,
                    tenant_id=tenant_id,
                    to_number=target,  # For emails, this holds the email address
                    status="pending"
                ) 
                for target in targets
            ]
            
            # This is ~100x faster than a loop for large lists
            self.db.bulk_save_objects(bulk_messages)

            # 3. Commit Transaction
            # This makes the job visible to the Celery Worker.
            self.db.commit()
            self.db.refresh(job)
            
            logger.info(f"Created Bulk Job {job.id} with {len(targets)} messages (Status: {status})")
            return job

        except SQLAlchemyError as e:
            self.db.rollback()
            if reserved:
                send_quota.release(tenant_id, reserved)
            logger.error(f"Failed to create bulk job: {e}")
            raise e

    def discard_job(self, job_id: int) -> None:
        """
        Remove a job that never reached the queue.

        The rows are written and committed before the publish, so a publish that
        fails has to take them back: a job row with nothing to run it is a
        campaign stuck at queued forever, and the allowance it reserved is spent
        on messages that will never leave.
        """
        job = self.db.get(BulkJob, job_id)
        if job is None:
            return
        rows = (
            self.db.query(BulkMessage)
            .filter(BulkMessage.job_id == job_id)
            .count()
        )
        self.db.query(BulkMessage).filter(BulkMessage.job_id == job_id).delete()
        self.db.delete(job)
        self.db.commit()
        if job.channel == "whatsapp" and rows:
            send_quota.release(job.tenant_id, rows)

    def create_email_job(
        self,
        tenant_id: int,
        to_email: str,
        subject: str,
        template_name: str,
        context: Optional[dict] = None,
    ) -> EmailQueue:
        """
        Creates a single email queue entry for async delivery.
        
        Args:
            tenant_id (int): Security context (stored for audit).
            to_email (str): Recipient email address.
            subject (str): Email subject line.
            template_name (str): Template identifier or 'custom'.
            context (dict): Template variables or body content.
            
        Returns:
            EmailQueue: The created email job instance.
        """
        try:
            email_job = EmailQueue(
                tenant_id=tenant_id,
                to_email=to_email,
                subject=subject,
                template_name=template_name,
                context=context or {},
                status="pending",
            )
            self.db.add(email_job)
            self.db.commit()
            self.db.refresh(email_job)
            logger.info(f"Created Email Job {email_job.id} to {to_email}")
            return email_job
        except SQLAlchemyError as e:
            self.db.rollback()
            logger.error(f"Failed to create email job: {e}")
            raise e

    def list_jobs(self, tenant_id: int, skip: int = 0, limit: int = 50) -> List[BulkJob]:
        """
        Lists bulk jobs for a specific tenant, ordered by creation date.
        """
        return (
            self.db.query(BulkJob)
            .filter(BulkJob.tenant_id == tenant_id)
            .order_by(BulkJob.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def count_jobs(self, tenant_id: int) -> int:
        """Number of bulk jobs in the workspace, for the list's total."""
        return (
            self.db.query(func.count(BulkJob.id))
            .filter(BulkJob.tenant_id == tenant_id)
            .scalar()
            or 0
        )

    def get_job_status(self, tenant_id: int, job_id: int) -> Optional[BulkJob]:
        """
        Fetches a bulk job by ID, scoped to tenant.
        """
        return (
            self.db.query(BulkJob)
            .filter(BulkJob.id == job_id, BulkJob.tenant_id == tenant_id)
            .first()
        )

    def run_job(self, job_id: int) -> Optional[BulkJob]:
        """
        Executes a queued job by iterating through pending messages and sending them.
        
        Design Note:
        - This is typically called by a background worker (Celery).
        - Uses 'Batch Processing' to manage memory.
        - Uses 'Incremental Commits' to save progress (Checkpointing).
        """
        # 1. Fetch Job
        job = self.db.get(BulkJob, job_id)
        if not job:
            logger.error(f"Job {job_id} not found.")
            return None

        # 2. Update Status to Running
        # Whether this job had already finished, before the status moves. A
        # retry of a finished job must not give its allowance back a second
        # time, or a workspace loses part of its day to a retry that changed
        # nothing.
        already_finished = job.status in ("completed", "partial", "failed", "held")
        job.status = "running"
        # The moment this run is known to be alive. A campaign that dies later
        # leaves this behind, and it is the only thing that tells a dead run
        # from a slow one: nothing else about a running campaign changes.
        job.last_progress_at = datetime.now(timezone.utc)
        self.db.commit()

        # 2b. Resolve this workspace's own number before touching a single
        # message. Raises CredentialsNotConfigured, which the worker turns into
        # a failed job: sending from the platform number would deliver under an
        # identity the recipient never messaged.
        creds = whatsapp_credentials(self.db, job.tenant_id)

        # Extract static job details to avoid re-fetching
        template_name = job.template_name
        language_code = job.language_code
        components = job.components
        # What each template variable means for this campaign. Empty for a job
        # built the old way, which sends the same components to everybody.
        tokens = job.personalisation or []

        logger.info(f"Starting execution of Bulk Job {job_id}")

        # The day as it stands around this campaign, read once for the run. The
        # counter already holds this campaign's whole list, so what the
        # workspace has spent on everything else is the counter minus the
        # messages this campaign still owes. Nothing else can move that number
        # while this run is going: every other door asks the counter first and
        # is refused while the reservation stands, and a release by another job
        # only makes this figure too high, which holds a message instead of
        # sending one.
        day_used = send_quota.used(job.tenant_id)
        owed = (
            self.db.query(func.count(BulkMessage.id))
            .filter(
                BulkMessage.job_id == job_id,
                BulkMessage.status.notin_(("sent", "failed", "skipped", "held")),
            )
            .scalar()
            or 0
        )
        spent_elsewhere = None if day_used is None else day_used - owed
        sent_this_run = 0
        # Rows this run skipped, which were reserved at creation like every other
        # row that was going to be attempted. They never reach the provider, so
        # their part of the day is given back at the end with the rest of what
        # never left - without this count the workspace loses that part of the
        # day to a consent that was withdrawn between building and sending.
        skipped_this_run = 0

        from app.services.consent_service import ConsentService

        consent_svc = ConsentService(self.db)

        while True:
            # The marker goes down before the batch is claimed, not after it.
            # This commit expires every loaded row, and the messages in the
            # batch are loaded objects: writing the marker after claiming them
            # made each one reload itself, which is the per-message query the
            # consent test counts. Before the claim, nothing is loaded yet.
            job.last_progress_at = datetime.now(timezone.utc)
            self.db.commit()

            # 3. Fetch Batch (Limit 50 to balance speed vs risk)
            # We select only 'pending' messages. This acts as a cursor.
            msgs = _claim(self.db, job_id)
            
            if not msgs:
                # No more pending messages, job is done.
                break

            # One query for the batch's contacts and one for their consent,
            # instead of four or five per message. Asked one message at a time
            # this was the slowest part of a campaign by a wide margin.
            contacts = consent_svc.contacts_by_number(
                job.tenant_id, [m.to_number for m in msgs]
            )
            allowed = consent_svc.decisions(
                job.tenant_id,
                [contact.id if contact else None for contact in contacts.values()],
                "whatsapp",
                "marketing",
            )

            for m in msgs:
                # The day, asked again before each message. The reservation was
                # made when this campaign was created and it is still the
                # refusal at the door; but a campaign can be accepted and then
                # outlive the day it was accepted into - an operator lowering
                # the allowance is the one way, since a second campaign and a
                # hand send both read the counter that already holds this
                # reservation and are refused. Without this the campaign sends
                # its whole list past a smaller day, which is the over-send a
                # reservation alone cannot catch. A row the day has no room for
                # is held with the sentence, not dropped, so the report says
                # what did not go out and why.
                if not send_quota.the_day_has_room(spent_elsewhere, sent_this_run):
                    m.status = "held"
                    m.last_error = send_quota.not_sent_today_sentence(
                        spent_elsewhere, sent_this_run
                    )
                    logger.info(
                        f"Job {job_id}: held {m.to_number}, the day has no room left"
                    )
                    continue

                # A campaign is marketing. Without a recorded yes for this
                # person, the send does not happen: the message is skipped with
                # the reason on it, so the job reports what it did not send.
                contact = contacts.get(m.to_number)
                if not allowed.get(contact.id if contact else None, False):
                    m.status = "skipped"
                    m.last_error = "no marketing consent for this customer"
                    skipped_this_run += 1
                    logger.info(f"Job {job_id}: skipped {m.to_number}, no marketing consent")
                    continue

                # Personalisation is per recipient, so it is resolved here and
                # not once for the job. A missing field with no fallback skips
                # this person with the reason, rather than sending a message
                # with a hole in it.
                message_components = components
                if tokens:
                    from app.services.personalisation import render

                    rendered = render(contact, tokens)
                    if not rendered.ok:
                        m.status = "skipped"
                        m.last_error = f"no value for {{{rendered.missing}}} and no fallback"
                        skipped_this_run += 1
                        logger.info(f"Job {job_id}: skipped {m.to_number}, missing {rendered.missing}")
                        continue
                    message_components = rendered.values

                # 4. The per-contact throttle, before the provider call.
                # The single-send route and the invoice path have called this
                # since it was written; this loop did not, so a campaign could
                # put twenty messages on one phone in a minute and mark all
                # twenty sent. The damage is not to the bill, it is to the person
                # holding the phone and to the number Meta restricts for it.
                # A refusal is waited out once, because a campaign is a queue and
                # the window resets in seconds; if it refuses again the row is
                # held with the reason rather than dropped, so the report says
                # what did not go out and why.
                if not _wait_for_the_throttle(job.tenant_id, m):
                    continue

                try:
                    # 5. Send Message (Sync Call)
                    # Relies on the client's internal retry logic for transient network errors.
                    whatsapp_client.send_template_sync(
                        phone_number_id=creds.phone_number_id,
                        access_token=creds.access_token,
                        to_number=m.to_number, 
                        template_name=template_name, 
                        language=language_code, 
                        components=message_components
                    )
                    m.status = "sent"
                    # The day is not counted again here: the campaign reserved
                    # its whole list at creation, and what does not leave is
                    # given back when the job finishes. What this run counts is
                    # its own sends, which is what the per-message check above
                    # needs to know how much of the day this campaign has spent
                    # so far.
                    sent_this_run += 1
                    # What this person was sent, for the campaign report.
                    m.rendered = _describe_sent(template_name, message_components)
                    
                except Exception as e:
                    # Capture the failure but DO NOT stop the job.
                    # Individual failure should not block the campaign.
                    _raise_credential_event(self.db, job.tenant_id, creds, m.to_number, e)
                    error_msg = failure_reason(e)
                    logger.warning(f"Job {job_id}: Failed to send to {m.to_number}. Error: {error_msg}")
                    
                    m.attempts += 1
                    m.status = "failed"
                    m.last_error = error_msg
            
            # 5. Checkpoint: Commit this batch
            # If the worker crashes here, we only lose the processing status of the last 50 messages,
            # not the whole job.
            try:
                self.db.commit()
                # Basic throttle to be a good API citizen (can be adjusted based on tier)
                time.sleep(1) 
            except SQLAlchemyError as db_err:
                logger.error(f"Job {job_id}: DB Commit failed for batch: {db_err}")
                self.db.rollback()
                # If DB is down, we must abort the loop to prevent infinite loops on the same batch.
                # The rows this worker had claimed go back to the queue so a
                # retry picks them up instead of leaving them stuck.
                _release(self.db, job_id)
                break

        # 6. Finalize Job
        # "Completed" has to mean the messages went out. A campaign where every
        # send failed is a failed campaign, not a finished one, and the list
        # screen shows this status as a green pill: reporting success for a
        # workspace with no provider configured told the user their campaign had
        # gone out when nothing had left the building.
        # Anything still claimed when the loop ends never left. Put it back and
        # count it as unsent rather than reporting the campaign as finished.
        _release(self.db, job_id)
        # One query for every count. Three separate counts were three round
        # trips for one sentence, and the per-batch query budget test is right
        # to hold this to a fixed number.
        by_status = dict(
            self.db.query(BulkMessage.status, func.count(BulkMessage.id))
            .filter(BulkMessage.job_id == job_id)
            .group_by(BulkMessage.status)
            .all()
        )
        unsent = by_status.get("pending", 0)
        sent = by_status.get("sent", 0)
        failed = by_status.get("failed", 0)
        # A message the per-contact limit held back is not a failure and not a
        # send. It has its own count so the campaign can say "12 were held back"
        # rather than folding them into "some messages were not delivered" with
        # no way to tell a bad number from a limit.
        held = by_status.get("held", 0)
        # The campaign reserved its whole list before it wrote anything. What
        # never left was counted anyway, so it is given back now: the day's
        # allowance should reflect messages that went out, not messages that
        # were attempted.
        never_left = unsent + failed + held + skipped_this_run
        if never_left and not already_finished:
            send_quota.release(job.tenant_id, never_left)
        if (failed or unsent or held) and not sent:
            job.status = "held" if held and not failed and not unsent else "failed"
        elif failed or unsent or held:
            job.status = "partial"
        else:
            job.status = "completed"
        self.db.commit()
        self.db.refresh(job)

        # The campaign has stopped, so this is the moment the person who
        # launched it can be told. Its own session: a notification that cannot
        # be written must not fail a campaign that has already sent.
        from app.services import notifications

        notifications.campaign_finished(self.db, job)

        logger.info(f"Bulk Job {job_id} execution completed.")
        return job

# Provider answers that mean "these credentials cannot send", not "this message
# was wrong": an HTTP 401/403, or Meta's own account-level codes for a locked,
# restricted or unregistered account.
CREDENTIAL_ERROR_CODES = {"190", "131031", "131042", "133010"}


def _raise_credential_event(db, tenant_id: int, creds, to_number: str, exc: Exception) -> None:
    """
    Record that the provider rejected the credentials, once per number.

    Read off the exception the provider actually raised: a status code or one of
    its account codes. Everything else - a bad template, an invalid recipient -
    is a message problem and stays on the message row.
    """
    from app.integrations.whatsapp_client import WhatsAppAPIError
    from app.services import notifications

    if not isinstance(exc, WhatsAppAPIError):
        return
    code = str(getattr(exc, "code", "") or "")
    status_code = getattr(exc, "status_code", None)
    if status_code not in (401, 403) and code not in CREDENTIAL_ERROR_CODES:
        return
    notifications.whatsapp_credentials_rejected(
        db,
        tenant_id=tenant_id,
        number=getattr(creds, "display_number", None) or getattr(creds, "phone_number_id", to_number),
        provider_code=code or (f"HTTP {status_code}" if status_code else None),
    )


def _describe_sent(template_name: str, components) -> str:
    """The message as the recipient would read it, as far as we can tell."""
    if isinstance(components, list) and all(isinstance(c, str) for c in components):
        return f"{template_name}: " + ", ".join(components)
    return template_name


#: How long a campaign may sit in the queue before it is treated as one nothing is
#: going to start. A campaign send is minutes; six hours is far past any backlog this
#: product's broker could hold, and the cost of being wrong in this direction is a
#: campaign that is stopped and can be launched again, not a campaign that goes out
#: twice. Too short a floor is the expensive mistake: it would stop a send that is
#: merely waiting its turn, and a stopped campaign is a person having to notice.
STUCK_AFTER = timedelta(hours=6)

#: How long a running campaign may go without moving before it is treated as one
#: whose worker died. A campaign send is minutes, so two hours is far past the
#: longest real send this product runs - and the expensive mistake is the other
#: direction: a floor short enough to stop a send that is merely slow turns one
#: stuck campaign into a half-sent one, which is a customer's messages.
RUNNING_FLOOR = timedelta(hours=2)


def reap_stuck_campaigns(
    db: Session,
    now: Optional[datetime] = None,
    stuck_after: timedelta = STUCK_AFTER,
    running_after: timedelta = RUNNING_FLOOR,
) -> List[int]:
    """
    Stop the campaigns that were queued and that nothing ever picked up.

    The exception path is already handled: a publish that fails takes its rows back
    and returns the allowance. This is the other half - a process that died between
    the commit and the publish, which has no exception to catch. Nothing in the
    codebase moves a row out of "queued" except a worker starting it, so without
    this the campaign looks like it is about to send for ever.

    Two things it will not do. It will not touch a campaign queued a moment ago,
    which is a send waiting its turn and exactly what the queue is for. And it will
    not touch anything that has started: "running" means a worker has it, and a
    reaper that guesses about a live send turns one stuck row into a partial send.

    What never left is given back to the day's allowance, the same way a campaign
    that failed on its own does, so a workspace does not lose part of its day to a
    campaign that never happened.

    The second half is the worker that died after the status moved. "running" with
    nothing else recorded is a state that says in progress for ever, and a dead
    worker and a slow one look identical from the row. So the worker writes
    last_progress_at as it moves, and a running campaign whose marker is older than
    RUNNING_FLOOR is stopped. A row written before that column existed has no
    marker, and queued_at is read instead - when the campaign entered the queue,
    which is the last moment anything is known to have happened.

    Stopping a running campaign gives back only what never left: the messages
    already sent are sent, and returning their allowance would let the workspace
    spend the same day twice.
    """
    now = now or datetime.now(timezone.utc)
    cutoff = now - stuck_after
    stuck = (
        db.query(BulkJob)
        .filter(
            BulkJob.status == "queued",
            BulkJob.queued_at.isnot(None),
            BulkJob.queued_at <= cutoff,
        )
        .all()
    )

    # A running campaign is judged by when it last moved. coalesce, so a row from
    # before the marker existed is read against queued_at rather than never being
    # reaped at all - which would leave the very rows this is for looking live.
    running_cutoff = now - running_after
    stalled = (
        db.query(BulkJob)
        .filter(
            BulkJob.status == "running",
            func.coalesce(BulkJob.last_progress_at, BulkJob.queued_at, BulkJob.created_at)
            <= running_cutoff,
        )
        .all()
    )

    if not stuck and not stalled:
        return []

    stopped: List[int] = []
    for job in stuck:
        never_left = (
            db.query(BulkMessage)
            .filter(BulkMessage.job_id == job.id, BulkMessage.status == "pending")
            .count()
        )
        job.status = "failed"
        job.completed_at = now
        job.last_error = (
            "This campaign was handed to the queue and nothing ever started it, so it "
            "was stopped rather than left looking like it was about to send."
        )
        db.commit()
        if job.channel == "whatsapp" and never_left:
            send_quota.release(job.tenant_id, never_left)
        stopped.append(job.id)
        logger.warning(
            "stopped a campaign nothing started",
            extra={
                "job_id": job.id,
                "tenant_id": job.tenant_id,
                "channel": job.channel,
                "queued_at": str(job.queued_at),
                "waited_hours": round((now - job.queued_at).total_seconds() / 3600, 1),
                "floor_hours": stuck_after.total_seconds() / 3600,
                "messages_never_sent": never_left,
                "allowance_returned": never_left if job.channel == "whatsapp" else 0,
            },
        )

    for job in stalled:
        # Only what never left comes back: the messages already sent are sent,
        # and returning their allowance would let the workspace spend the same
        # day twice.
        never_left = (
            db.query(BulkMessage)
            .filter(BulkMessage.job_id == job.id, BulkMessage.status == "pending")
            .count()
        )
        last_moved = job.last_progress_at or job.queued_at or job.created_at
        job.status = "failed"
        job.completed_at = now
        job.last_error = (
            "This campaign stopped moving and nothing is working on it, so it was "
            "stopped rather than left looking like it was still sending."
        )
        db.commit()
        if job.channel == "whatsapp" and never_left:
            send_quota.release(job.tenant_id, never_left)
        stopped.append(job.id)
        logger.warning(
            "stopped a campaign that stopped moving",
            extra={
                "job_id": job.id,
                "tenant_id": job.tenant_id,
                "channel": job.channel,
                "last_progress_at": str(last_moved),
                "silent_minutes": round((now - last_moved).total_seconds() / 60, 1),
                "floor_minutes": running_after.total_seconds() / 60,
                "messages_never_sent": never_left,
                "allowance_returned": never_left if job.channel == "whatsapp" else 0,
            },
        )
    return stopped
