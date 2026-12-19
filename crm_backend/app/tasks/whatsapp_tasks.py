# app/tasks/whatsapp_tasks.py
"""
Module: WhatsApp Background Tasks
Context: Pod C - Async Workers

Defines Celery tasks for executing long-running bulk messaging jobs.
Acts as the bridge between the Message Broker (Redis) and the Domain Service.
"""

import logging
from app.core.celery_app import celery_app
from app.database import worker_session
from app.services.bulk_service import BulkService
from app.models.bulk import BulkJob

logger = logging.getLogger(__name__)

@celery_app.task(name="process_bulk_whatsapp_job", bind=True, max_retries=1)
def process_bulk_whatsapp_job(self, job_id: int):
    """
    Celery task to execute a Bulk Job.
    
    Args:
        job_id (int): ID of the BulkJob to process.
    """
    # Create a new DB session for this specific task execution
    db = worker_session()
    
    try:
        logger.info(f"Worker: Starting Bulk Job {job_id}")
        
        # Initialize Service
        svc = BulkService(db)
        
        # Execute Logic
        # The service handles the iteration, sending, and per-message error logging.
        job = svc.run_job(job_id)
        
        if not job:
            logger.error(f"Worker: Job {job_id} not found in DB.")
            return "Job Not Found"
            
        logger.info(f"Worker: Bulk Job {job_id} finished with status: {job.status}")
        return f"Completed: {job.status}"
        
    except Exception as e:
        logger.critical(f"Worker: Bulk Job {job_id} CRASHED. Error: {e}")
        
        # Failsafe: Mark job as failed if the code crashes
        # otherwise it will look like it's "running" forever in the UI.
        try:
            job = db.get(BulkJob, job_id)
            if job:
                job.status = "failed"
                db.commit()
        except:
            # If DB is down, there's nothing we can do but log it.
            logger.error("Worker: Could not update job status to failed due to DB error.")
            pass 
            
        # Re-raise to ensure Celery marks the task as failed in Redis
        # Countdown=60 gives the system a minute to recover before (optionally) retrying
        raise self.retry(exc=e, countdown=60)
        
    finally:
        # Always close the session to return the connection to the pool
        db.close()

@celery_app.task(name="fetch_inbound_media", bind=True, max_retries=2, default_retry_delay=120)
def fetch_inbound_media(self, tenant_id: int, media_row_id: int):
    """
    Fetch one file a customer sent, and keep it.

    Queued by the webhook with the media id and nothing else. It runs here rather
    than in the request for two reasons: Meta retries a webhook it did not get a
    200 for, so the handler must answer fast; and the download URL Meta hands out
    expires in five minutes, so it cannot be the thing that sits in the queue -
    the worker asks for a fresh one.

    The row records the outcome either way, so a failure is visible in the thread
    instead of vanishing with the log line.
    """
    from app.services import inbound_media

    db = worker_session()
    try:
        row = inbound_media.fetch_and_store(db, tenant_id, media_row_id)
        if row is None:
            return "Not Found"
        return row.state
    except Exception as exc:  # pragma: no cover - the service handles the known failures
        logger.exception("Worker: inbound media %s for workspace %s crashed: %s", media_row_id, tenant_id, exc)
        raise self.retry(exc=exc)
    finally:
        db.close()
