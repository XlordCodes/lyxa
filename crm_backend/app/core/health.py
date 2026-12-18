# app/core/health.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.database import get_db
from app.core.context import get_request_id
from app.core.redaction import redact_secrets
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ops", tags=["Ops/Health"])

@router.get("/health")
def liveness():
    """
    Simple probe to check if the API process is running.
    Used by Docker/K8s to restart the container if it hangs.
    """
    return {"status": "alive"}

@router.get("/limits")
def limits():
    """
    What the public rate limiter could not count.

    The request limiter fails open on purpose, because refusing every password
    reset during a cache outage is worse than the flood it guards. Failing open
    silently is the part that is not allowed: this is where the number shows.
    """
    from app.services.public_rate_limit import unavailable_report

    return {"rate_limit": unavailable_report()}


@router.get("/ready")
def readiness(db: Session = Depends(get_db)):
    """
    Readiness probe: "Can I serve traffic?"

    Returns 503 when the database cannot be reached, so a load balancer stops
    routing traffic here.

    The body says that and nothing else. It used to append the driver's own
    message, which is a string that can quote the connection string it was
    given - and this route answers without authentication, so the one place a
    password must never appear was the one place anyone could ask. The cause is
    logged against the request id instead, redacted, which is where an operator
    looks anyway.
    """
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception as exc:
        logger.error(
            "readiness check failed: %s",
            redact_secrets(f"{type(exc).__name__}: {exc}", limit=500),
            extra={"request_id": get_request_id()},
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connectivity failed. The failure is in the server log against this request id.",
        )
