# app/tasks/scheduler.py
"""
Module: Periodic Scheduler
Context: Pod C - Async Infrastructure

This module is registered in the Celery Beat schedule (celery_app.py).
It acts as a 'Cron' trigger for time-sensitive events like scheduled broadcasts.
"""

import logging
from datetime import datetime, timezone
from app.core.celery_app import celery_app
from app.database import worker_session
from app.models.bulk import BulkJob
from app.services import bulk_service
from app.tasks.whatsapp_tasks import process_bulk_whatsapp_job
from app.tasks.email_tasks import process_bulk_email_job

logger = logging.getLogger(__name__)

@celery_app.task(name="check_scheduled_jobs")
def check_scheduled_jobs() -> dict:
    """
    Periodic Task: Runs every minute (configured in celery_app).
    Checks DB for jobs with status='scheduled' and scheduled_at <= NOW.

    Returns what it dispatched and what it could not, because a campaign that
    never left is a thing somebody has to be able to see.
    """
    dispatched = failed = 0
    reaped: list = []
    crashed = False
    db = worker_session()
    try:
        now = datetime.now(timezone.utc)

        # A campaign nothing ever started is stopped here, before the dispatch work
        # and outside the "are there any due jobs" question: this task is the only
        # thing that runs on a timer over campaigns, so if it does not look, nobody
        # does. Only the old ones - see STUCK_AFTER.
        reaped = bulk_service.reap_stuck_campaigns(db, now=now)

        # 1. Find Due Jobs
        # We look for 'scheduled' jobs whose time has passed.
        due_jobs = db.query(BulkJob).filter(
            BulkJob.status == "scheduled",
            BulkJob.scheduled_at <= now
        ).all()
        
        if not due_jobs:
            return {"dispatched": 0, "failed": 0, "crashed": False, "reaped": len(reaped)}
            
        logger.info(f"Scheduler: Found {len(due_jobs)} due jobs.")
        
        for job in due_jobs:
            job_id = job.id
            try:
                # 2. State Change (Atomic)
                # We mark it as 'queued' immediately so the next scheduler run 
                # (in 1 min) doesn't pick it up again if the worker is slow.
                job.status = "queued"
                # When it was queued, in the same commit as the status: the reaper
                # in bulk_service.py needs a date to tell a campaign waiting its turn
                # from one nothing is ever going to start.
                job.queued_at = now
                db.commit()
                
                # 3. Dispatch to Worker
                channel = getattr(job, "channel", "whatsapp")
                if channel == "email":
                    process_bulk_email_job.delay(job_id)
                else:
                    process_bulk_whatsapp_job.delay(job_id)
                    
                dispatched += 1
                logger.info(f"Scheduler: Dispatched Job {job_id} to Worker Queue ({channel})")
                
            except Exception as inner_e:
                failed += 1
                logger.error(f"Scheduler: Failed to dispatch Job {job_id}: {inner_e}")
                # Rollback only affects the current job loop
                db.rollback()
                # The row was already moved to "queued" before the dispatch, so a
                # failure here left a campaign that will never send looking like
                # one that is about to. Nothing picks up "queued" again, so it
                # would sit there for ever: say it failed instead.
                try:
                    stuck = db.get(BulkJob, job_id)
                    if stuck is not None:
                        stuck.status = "failed"
                        db.commit()
                except Exception:
                    db.rollback()
                    logger.exception(
                        "Scheduler: could not mark job %s failed after a dispatch error", job_id
                    )

    except Exception as e:
        crashed = True
        logger.error(f"Scheduler Critical Error: {e}")
    finally:
        db.close()
    return {
        "dispatched": dispatched,
        "failed": failed,
        "crashed": crashed,
        "reaped": len(reaped),
    }