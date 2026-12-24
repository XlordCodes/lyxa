# app/services/export_guard.py
"""
Module: Export Guard
Context: Pod B - Business Logic

An export is the one read that leaves the product as a file: a whole customer
list, in one request, in a format that opens in a spreadsheet. That is a support
agent's legitimate Tuesday and it is also exactly what taking a customer list
looks like, so it is capped, and every one of them is written down.

Two rules, both about the workspace rather than the person:

- **Capped.** A workspace may take a limited number of exports per hour. The
  counter lives in Redis, next to the AI quota, because it is the same kind of
  thing: a shared budget rather than a per-user one.
- **Written down.** Each export records who asked, for which list, with which
  filters and how many rows came back. A row count that jumps from 40 to 40,000
  is the signal, and it only exists if the count was recorded.

Deliberate choices, matching the AI quota:

- **Redis down means allow.** An export that fails because a cache blipped is
  worse than the risk this guards against. The failure is logged.
- **Quota 0 disables the limiter** for deployments that want the old behaviour.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import HTTPException, status

from app.core.cache import get_counter_sync, increment_counter_sync
from app.core.config import settings

logger = logging.getLogger(__name__)

KEY_PREFIX = "export:quota"


def hourly_limit() -> int:
    """The configured limit, read per call so a deployment can change it."""
    return int(settings.EXPORT_HOURLY_QUOTA or 0)


def quota_key(tenant_id: int, now: Optional[datetime] = None) -> str:
    """One counter per workspace per clock hour."""
    hour = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H")
    return f"{KEY_PREFIX}:{tenant_id}:{hour}"


def seconds_until_reset(now: Optional[datetime] = None) -> int:
    """How long until the hourly allowance starts again, plus a minute of slack so a skewed clock cannot reset it twice."""
    current = now or datetime.now(timezone.utc)
    next_hour = (current + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    return int((next_hour - current).total_seconds()) + 60


def check(tenant_id: int) -> int:
    """
    Refuse an export the workspace has no allowance for, counting nothing.

    Read before the rows are read, so a workspace over its limit does not make
    the database assemble a file it will not receive. The counting happens in
    ``consume`` once the export has actually happened: a refused or failed
    export is not an export, and it used to cost one of the hour's worth.
    """
    limit = hourly_limit()
    if limit <= 0:
        return 0

    used = get_counter_sync(quota_key(tenant_id))
    if used is None:
        # Fail open, deliberately: refusing to let someone export their own data
        # because a cache is down is worse than the abuse this prevents.
        logger.warning(
            "Export counter unavailable; allowing the export for tenant %s.", tenant_id
        )
        return 0

    if used >= limit:
        resets_in = seconds_until_reset()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"This workspace has taken its {limit} exports for this hour. "
                "The limit resets on the hour."
            ),
            headers={"Retry-After": str(max(1, resets_in))},
        )
    return used


def consume(tenant_id: int) -> int:
    """Count one export that actually happened."""
    limit = hourly_limit()
    if limit <= 0:
        return 0

    used = increment_counter_sync(quota_key(tenant_id), seconds_until_reset())
    if used is None:
        logger.warning(
            "Export counter unavailable; not counting the export for tenant %s.",
            tenant_id,
        )
        return 0
    return used


def record(
    db,
    *,
    tenant_id: int,
    actor_id: Optional[int],
    dataset: str,
    row_count: int,
    truncated: bool,
    filters: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Write the export down, in the audit log the workspace can read back.

    A failure here does not fail the export: the file is already built, and
    losing the record is worse than losing the file but not worse than both.
    """
    from app.services.audit_service import AuditService

    try:
        AuditService(db).log_event(
            actor_id=actor_id,
            entity="Export",
            entity_id=0,
            action="export",
            # The facts belong in changes: a reader of the trail looks at what
            # changed, and an empty object there says the export did nothing.
            changes={
                "dataset": dataset,
                "rows": row_count,
                "truncated": truncated,
                "filters": filters or {},
            },
            tenant_id=tenant_id,
        )
        # Committed here because nothing else will: the route that calls this
        # streams the file and returns, and the request session is closed
        # without a commit. The row was written and rolled back every time,
        # which is why the audit log held no export at all.
        db.commit()
    except Exception:  # pragma: no cover - the file matters more than the record
        logger.exception("could not record an export of %s", dataset)
        db.rollback()


