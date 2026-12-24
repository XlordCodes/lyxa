"""
What a deployment can ask about the running service.

``/ops/health`` says the process is up, and is what a restart probe should use.
``/ops/ready`` checks the database, and is the one that should take a pod out of
rotation. ``/ops/limits`` exists because the public rate limiter fails open on
purpose, and a limiter that fails open without saying so is a hole nobody sees.
"""

# app/core/health.py
from fastapi import APIRouter, Depends, HTTPException, Request, status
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
def limits(request: Request):
    """
    What the public rate limiter could not count.

    The request limiter fails open on purpose, because refusing every password
    reset during a cache outage is worse than the flood it guards. Failing open
    silently is the part that is not allowed: this is where the number shows.

    It is a number about our own machinery, so a production deployment serves it
    only to a caller with the ops token - the same token /metrics uses. It was
    anonymous in every environment, which told anyone probing a live address how
    much of the limiter was down.
    """
    from app.core.config import is_production
    from app.metrics.prometheus import ops_token_ok
    from app.services.public_rate_limit import unavailable_report

    if is_production() and not ops_token_ok(request):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")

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
