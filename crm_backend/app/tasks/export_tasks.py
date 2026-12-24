# app/tasks/export_tasks.py
"""
Building an export off the request.

The route writes the row and hands the id here. Everything the job needs is on
that row - the workspace, the kind, the filters - so a worker that restarts
mid-build loses the file and nothing else: the job is rebuilt from the row, or
it fails with a reason the screen can show.
"""

import logging

from app.core.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="build_export_job", bind=True, max_retries=0)
def build_export_job(self, job_id: int):
    """The worker's entry point: write the job's file and record where it went."""
    from app.services import export_jobs

    export_jobs.run(job_id)
