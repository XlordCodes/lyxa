# app/services/idempotency.py
"""
Module: Idempotency
Context: Outbound sends

A send is the one thing a retry must not repeat. A client that times out has no
way to know whether the message left, so it tries again; the key is how the
server tells the two attempts apart from two real sends.

The order matters:

1. reserve the key before the provider is called, so two requests racing on one
   key cannot both send;
2. finish it with the answer the first request got, so a retry is answered
   rather than re-sent;
3. if the first request is still running when the retry arrives, say so with a
   409 instead of sending a second message.
"""

import hashlib
import json
from typing import Any, Dict, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.idempotency import IdempotencyKey

MAX_KEY_LENGTH = 128


class IdempotencyConflict(ValueError):
    """The same key was used for a different request, or is still running."""

    status_code = 409


def fingerprint(payload: Any) -> str:
    """A stable hash of a request body, so the same request is recognised however it is spelled."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def reserve(
    db: Session, tenant_id: int, key: Optional[str], endpoint: str, payload: Any
) -> Optional[Dict[str, Any]]:
    """
    Claim a key, or hand back what the first request with it returned.

    Returns None when this request owns the key and should do the work. Returns
    the stored body when this is a retry of a finished request.
    """
    if not key:
        return None
    if len(key) > MAX_KEY_LENGTH:
        raise IdempotencyConflict(f"An idempotency key may be at most {MAX_KEY_LENGTH} characters.")

    digest = fingerprint(payload)
    row = IdempotencyKey(tenant_id=tenant_id, key=key, endpoint=endpoint, request_hash=digest)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(IdempotencyKey)
            .filter(IdempotencyKey.tenant_id == tenant_id, IdempotencyKey.key == key)
            .one()
        )
        if existing.request_hash != digest or existing.endpoint != endpoint:
            raise IdempotencyConflict(
                "This idempotency key was already used for a different request."
            )
        if existing.status_code == 0:
            raise IdempotencyConflict(
                "A request with this idempotency key is still running. Wait for it rather than "
                "sending again."
            )
        return existing.response
    return None


def complete(db: Session, tenant_id: int, key: Optional[str], status_code: int, response: Any) -> None:
    """Record the answer, so a retry gets the same one."""
    if not key:
        return
    row = (
        db.query(IdempotencyKey)
        .filter(IdempotencyKey.tenant_id == tenant_id, IdempotencyKey.key == key)
        .first()
    )
    if row is None:
        return
    row.status_code = status_code
    row.response = response
    db.commit()


def release(db: Session, tenant_id: int, key: Optional[str]) -> None:
    """Give the key back after a failure, so the caller can retry it."""
    if not key:
        return
    db.query(IdempotencyKey).filter(
        IdempotencyKey.tenant_id == tenant_id, IdempotencyKey.key == key
    ).delete()
    db.commit()
