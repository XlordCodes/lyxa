# app/tasks/recurring_tasks.py
"""
Once a day, issue the invoices that standing schedules owe.

Cross-tenant like the dunning sweep, and for the same reason: the list of
workspaces with a schedule is itself the work. Each workspace runs in its own
transaction, so a workspace with a broken schedule does not stop the rest.

Nothing is issued for a workspace with no active schedule, which is what makes
this safe to ship: a deploy cannot invent an invoice.
"""

import logging
from datetime import datetime, timezone

from app.core.celery_app import celery_app
from app.database import worker_session
from app.services import recurring_invoices

logger = logging.getLogger(__name__)


@celery_app.task(name="issue_recurring_invoices")
def issue_recurring_invoices() -> dict:
    """Issue what is due today, and report the counts rather than the list."""
    today = datetime.now(timezone.utc).date()
    issued = failed = skipped = 0
    workspaces = 0

    with worker_session() as db:
        tenant_ids = recurring_invoices.workspaces_with_schedules(db)

    for tenant_id in tenant_ids:
        workspaces += 1
        with worker_session() as db:
            try:
                outcomes = recurring_invoices.run(db, tenant_id, today=today)
            except Exception:  # noqa: BLE001 - one workspace must not stop the rest
                logger.exception("recurring invoices failed for workspace %s", tenant_id)
                # Counted, not just logged. These counts are what an operator
                # reads to decide whether the night went well, and a workspace
                # that threw reported as "failed: 0" says it was fine when
                # nobody billed it.
                failed += 1
                continue
        for outcome in outcomes:
            if outcome.status == "issued":
                issued += 1
            elif outcome.status == "failed":
                failed += 1
            else:
                skipped += 1

    logger.info(
        "recurring invoices swept",
        extra={"workspaces": workspaces, "issued": issued, "failed": failed, "skipped": skipped},
    )
    return {"workspaces": workspaces, "issued": issued, "failed": failed, "skipped": skipped}
