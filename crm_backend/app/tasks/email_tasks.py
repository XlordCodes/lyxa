# app/tasks/email_tasks.py
"""
Module: Email Background Tasks
Context: Pod C - Async Notifications

Processes the Email Queue.
Decouples the API (fast response) from the SMTP/Resend layer (slow/flaky).
"""

import logging
import time
from datetime import datetime, timezone

from app.core.celery_app import celery_app
from app.database import worker_session
from app.services.bulk_service import failure_reason
from app.models.bulk import EmailQueue, BulkJob, BulkMessage
from app.services.email_service import Emailer, EmailSuppressed

logger = logging.getLogger(__name__)

def _notify_invoice_failed(email_job, reason: str) -> None:
    """Tell the workspace that an invoice email was refused.

    Only for emails that are about an invoice; every other send already has its
    own outcome on the queue row. Its own session, so this cannot fail the send.
    """
    from app.database import worker_session
    from app.services import notifications

    db = worker_session()
    try:
        notifications.invoice_email_failed(db, email_job, reason)
    finally:
        db.close()


def _record_on_invoice(db, email_job, status: str, error: str = None) -> None:
    """
    Put the outcome on the invoice this email was about.

    A queue row is the worker's record; the invoice row is the user's. Without
    this the screen could only ever say "queued", which is what it used to do
    while claiming "sent".
    """
    context = email_job.context or {}
    invoice_id = context.get("invoice_id") if isinstance(context, dict) else None
    if not invoice_id:
        return

    from app.models.finance import Invoice

    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.tenant_id == email_job.tenant_id)
        .first()
    )
    if invoice is None:
        logger.warning(
            f"Email Task: invoice {invoice_id} for email job {email_job.id} is not in "
            f"tenant {email_job.tenant_id}; outcome not recorded."
        )
        return

    invoice.last_email_status = status
    invoice.last_email_error = error
    invoice.last_emailed_at = datetime.now(timezone.utc)
    db.commit()


@celery_app.task(name="send_email_task", bind=True, max_retries=3, default_retry_delay=60)
def send_email_task(self, email_job_id: int):
    """
    Celery task to process a specific email job from the DB queue.
    
    Args:
        email_job_id (int): Primary Key of the EmailQueue record.
    """
    db = worker_session()
    try:
        # 1. Fetch Job
        email_job = db.query(EmailQueue).filter(EmailQueue.id == email_job_id).first()
        
        if not email_job:
            logger.error(f"Email Task: Job {email_job_id} not found in DB.")
            return

        # 2. Initialize Service
        # The Emailer handles the Resend connection and template rendering
        emailer = Emailer()
        
        # 3. Attempt Delivery
        try:
            emailer.send_mail(
                db=db,
                tenant_id=email_job.tenant_id,
                to_email=email_job.to_email,
                subject=email_job.subject,
                template_name=email_job.template_name,
                context=email_job.context
            )
            
            # 4. Success Path
            email_job.status = "sent"
            # Reset error log if it succeeded after a retry
            email_job.last_error = None 
            db.commit()
            _record_on_invoice(db, email_job, "sent")
            logger.info(f"Email Task: Job {email_job_id} sent successfully.")
            
        except EmailSuppressed as e:
            # 5a. Not configured, so nothing left the building. Retrying cannot
            # fix a missing key, and calling it "sent" records mail that never
            # went out.
            logger.error(f"Email Task: Job {email_job_id} not sent: {e}")
            email_job.status = "failed"
            email_job.last_error = str(e)
            db.commit()
            _record_on_invoice(db, email_job, "failed", str(e))
            _notify_invoice_failed(email_job, str(e))
            return

        except Exception as e:
            # 5. Failure Path
            logger.error(f"Email Task: Job {email_job_id} failed: {e}")
            
            email_job.last_error = str(e)
            email_job.attempts += 1
            
            # If we have retries left, the status remains 'pending' (or 'retrying')
            # If we are out of retries, we mark it 'failed'.
            if self.request.retries >= self.max_retries:
                email_job.status = "failed"
            
            # Commit the attempt count/error before retrying
            db.commit()
            if email_job.status == "failed":
                _record_on_invoice(db, email_job, "failed", failure_reason(e))
                _notify_invoice_failed(email_job, failure_reason(e))
            
            # Trigger Celery Retry
            raise self.retry(exc=e)

        # Commit final success state
        db.commit()

    except Exception as e:
        # Catch-all for DB errors or other critical failures
        logger.critical(f"Email Task Critical Error: {e}")
        # We don't retry DB connection errors indefinitely to avoid hammering the DB
    finally:
        db.close()


@celery_app.task(name="process_bulk_email_job", bind=True, max_retries=1)
def process_bulk_email_job(self, job_id: int):
    """
    Celery task to execute a Bulk Email Job using BulkMessage rows.
    """
    db = worker_session()
    try:
        logger.info(f"Worker: Starting Bulk Email Job {job_id}")
        
        job = db.get(BulkJob, job_id)
        if not job:
            logger.error(f"Worker: Email Job {job_id} not found in DB.")
            return "Job Not Found"
            
        job.status = "running"
        db.commit()
        
        emailer = Emailer()
        
        while True:
            msgs = (
                db.query(BulkMessage)
                .filter(BulkMessage.job_id == job_id, BulkMessage.status == "pending")
                .limit(50)
                .all()
            )
            
            if not msgs:
                break
                
            for m in msgs:
                try:
                    subject = job.email_subject or "Broadcast Message"

                    # A campaign is marketing. Without a recorded yes for this
                    # person the send does not happen, and the reason stays on
                    # the message: the same rule the WhatsApp path applies, so
                    # one channel cannot become the way around consent.
                    from app.services.consent_service import ConsentService

                    consent_svc = ConsentService(db)
                    contact = consent_svc.find_contact_by_email(job.tenant_id, m.to_number)
                    if not consent_svc.allows(
                        job.tenant_id, contact.id if contact else None, "email", "marketing"
                    ):
                        m.status = "skipped"
                        m.last_error = "no marketing consent for this customer"
                        logger.info(f"Job {job_id}: skipped {m.to_number}, no marketing consent")
                        continue

                    context = {}
                    headers = {}

                    # The body carries {field|fallback} tokens. Filling them here
                    # is what makes the message personal; a field with no value
                    # and no fallback skips this person instead of sending a gap.
                    from app.services.personalisation import fill_text

                    body, missing = fill_text(
                        job.email_body or "", contact, job.personalisation or []
                    )
                    if missing:
                        m.status = "skipped"
                        m.last_error = f"no value for {{{missing}}} and no fallback"
                        logger.info(f"Job {job_id}: skipped {m.to_number}, missing {missing}")
                        continue
                    if contact is not None:
                        # The link that makes "no" work without a reply. It is
                        # in the footer for a person and in the headers for the
                        # provider's own unsubscribe button.
                        from app.core.config import settings
                        from app.services.unsubscribe import make_token

                        token = make_token(job.tenant_id, contact.id, "email")
                        url = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/v1/api/unsubscribe/{token}"
                        body = (
                            body
                            + f'<p style="margin-top:28px;font-size:12px;color:#686C73">'
                            f'You are receiving this because you agreed to hear from us. '
                            f'<a href="{url}">Unsubscribe</a>.</p>'
                        )
                        headers = {
                            "List-Unsubscribe": f"<{url}>",
                            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
                        }
                    if body:
                        context["body"] = body

                    template_name = "custom" if job.email_body else job.template_name

                    emailer.send_mail(
                        db=db,
                        tenant_id=job.tenant_id,
                        to_email=m.to_number,
                        subject=subject,
                        template_name=template_name,
                        context=context,
                        extra_headers=headers or None,
                    )
                    m.status = "sent"
                    # The report shows the words that went out, footer and all,
                    # rather than rebuilding them from the campaign.
                    m.rendered = body or subject
                except EmailSuppressed as inner_e:
                    # Same rule as the single-send path: no key means the
                    # message never left, so it is failed, not sent.
                    logger.warning(f"Job {job_id}: Email to {m.to_number} not sent. {inner_e}")
                    m.status = "failed"
                    m.last_error = str(inner_e)
                except Exception as inner_e:
                    logger.warning(f"Job {job_id}: Failed to send email to {m.to_number}. Error: {inner_e}")
                    m.attempts += 1
                    m.status = "failed"
                    m.last_error = failure_reason(inner_e)
                    
            try:
                db.commit()
                time.sleep(1)
            except Exception as db_err:
                logger.error(f"Job {job_id}: DB Commit failed for email batch: {db_err}")
                db.rollback()
                break
                
        # Same rule as the WhatsApp runner: a campaign is only "completed" when
        # the mail actually left. Every send failing is a failed campaign.
        sent = (
            db.query(BulkMessage)
            .filter(BulkMessage.job_id == job_id, BulkMessage.status == "sent")
            .count()
        )
        failed = (
            db.query(BulkMessage)
            .filter(BulkMessage.job_id == job_id, BulkMessage.status == "failed")
            .count()
        )
        if failed and not sent:
            job.status = "failed"
        elif failed and sent:
            job.status = "partial"
        else:
            job.status = "completed"
        db.commit()

        # The campaign has stopped. Told here rather than when it was queued,
        # so nobody reads "sent" about mail that never left.
        from app.services import notifications

        notifications.campaign_finished(db, job)

        logger.info(f"Worker: Bulk Email Job {job_id} finished")
        return f"Completed: {job.status}"
        
    except Exception as e:
        logger.critical(f"Worker: Bulk Email Job {job_id} CRASHED. Error: {e}")
        try:
            job = db.get(BulkJob, job_id)
            if job:
                job.status = "failed"
                db.commit()
        except Exception:
            # Swallowing this left the job stuck in "processing" with nothing in
            # the log to say why. It still must not replace the original error.
            logger.exception(f"Job {job_id}: could not mark the job as failed after a crash")
        raise self.retry(exc=e, countdown=60)
    finally:
        db.close()