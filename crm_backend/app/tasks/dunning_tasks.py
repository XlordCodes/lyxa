# app/tasks/dunning_tasks.py
"""
Once a day, chase the invoices that are worth chasing.

It runs as a cross-tenant worker because it is handed no tenant: the list of
workspaces that switched dunning on is itself the work. Each one is then run in
its own transaction, so a workspace with a broken invoice does not stop the rest.

Nothing goes out for a workspace that has not turned it on. That is the whole
safety of shipping this: a deploy must not email anybody.
"""

import logging
from datetime import datetime, timezone

from app.core.celery_app import celery_app
from app.database import worker_session
from app.services import dunning

logger = logging.getLogger(__name__)


@celery_app.task(name="send_invoice_reminders")
def send_invoice_reminders() -> dict:
    """Send what is due today, and report the counts rather than the list."""
    now = datetime.now(timezone.utc)
    sent = failed = skipped = 0
    workspaces = 0

    with worker_session() as db:
        tenant_ids = dunning.workspaces_with_dunning(db)

    for tenant_id in tenant_ids:
        workspaces += 1
        with worker_session() as db:
            try:
                outcomes = dunning.run(db, tenant_id, now)
            except Exception:  # noqa: BLE001 - one workspace must not stop the rest
                # Counted, not only logged. This is the number an operator reads
                # to decide whether the night went well, and a workspace that
                # threw reported as "failed: 0" says nobody needed chasing when
                # in fact nobody was chased.
                logger.exception("dunning failed for workspace %s", tenant_id)
                failed += 1
                continue
        for outcome in outcomes:
            if outcome.status == "sent":
                sent += 1
            elif outcome.status == "failed":
                failed += 1
            else:
                skipped += 1

    logger.info(
        "invoice reminders swept",
        extra={"workspaces": workspaces, "sent": sent, "failed": failed, "skipped": skipped},
    )
    return {"workspaces": workspaces, "sent": sent, "failed": failed, "skipped": skipped}
