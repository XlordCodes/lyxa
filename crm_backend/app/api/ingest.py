# app/api/ingest.py
"""
Module: Ingest API
Context: Pod C - AI Access.

Two halves, with different callers and different security.

**Managing keys** (``/ingest-keys``) is an admin action inside the app: issue,
list, rotate, revoke, point a calendar feed. The workspace comes from the signed
in user. The secret is returned once, at issue or rotation, and never again.

**Ingesting** (``/ingest/email``, ``/ingest/calendar``) is called by something
outside the app: a mail provider posting a forwarded message, a script posting a
calendar. There is no user and no session. The credential is the ingest key,
either as ``X-Ingest-Key`` or as the local part of the forward-to address the
provider posted to. The workspace is read from that key, and the session is then
confined to it before a single row is written.

What this path refuses on purpose: a malformed key, an unknown key and a revoked
key all get the same 401 and the same body, so the endpoint is not an oracle for
which keys exist. Nothing here logs the key. Nothing here reads a CRM record:
an ingest writes an activity and touches nothing else.
"""

import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from contextlib import contextmanager

from app.core.context import get_tenant_id, set_tenant_id
from app.core.reauth import CONFIRM_HEADER, require_password
from app.core.permissions import require_admin
from app.database import apply_tenant_context, get_db, get_identity_db
from app.models.auth import User
from app.models.ingest_key import IngestKey
from app.services.activity_parsers import parse_email, parse_ics
from app.services.activity_service import ActivityError, ActivityService
from app.services.ingest_key_service import (
    IngestKeyError,
    IngestKeyNotFound,
    IngestKeyService,
    address_prefix,
    forward_address,
)

router = APIRouter()
logger = logging.getLogger(__name__)

# One message, one request. A mail provider will not send more than this and a
# caller that does is not sending an email.
MAX_INBOUND_BYTES = 1_000_000
_HTML_TAG = re.compile(r"<[^>]+>")


def _refuse() -> HTTPException:
    """One refusal for every bad key: no hint about which part was wrong."""
    return HTTPException(status_code=401, detail="A valid ingest key is required.")


# --- key management --------------------------------------------------------

class KeyRequest(BaseModel):
    label: str = Field("Ingest key", max_length=120)


class FeedRequest(BaseModel):
    feed_url: Optional[str] = Field(None, max_length=1000)


class KeyOut(BaseModel):
    id: int
    label: str
    prefix: str
    created_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    feed_url: Optional[str] = None
    feed_last_polled_at: Optional[datetime] = None
    feed_last_error: Optional[str] = None


class IssuedKey(KeyOut):
    # Returned once, at issue or rotation. There is no endpoint that shows it again.
    secret: str
    address: str


def _out(row: IngestKey) -> KeyOut:
    return KeyOut(
        id=row.id,
        label=row.label,
        prefix=row.prefix,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
        feed_url=row.feed_url,
        feed_last_polled_at=row.feed_last_polled_at,
        feed_last_error=row.feed_last_error,
    )


def _issued(row: IngestKey, secret: str) -> IssuedKey:
    return IssuedKey(**_out(row).model_dump(), secret=secret, address=forward_address(secret))


@router.post("/ingest-keys", response_model=IssuedKey, status_code=201)
def create_key(
    payload: KeyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Issue an ingest key, and answer with its secret once.

    Only a hash is stored, so this response is the one place the secret is
    readable: a workspace that loses it rotates the key instead.
    """
    try:
        row, secret, address = IngestKeyService(db).create(
            tenant_id=current_user.tenant_id, user_id=current_user.id, label=payload.label
        )
    except IngestKeyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    logger.info("Issued ingest key %s for workspace %s", row.prefix, row.tenant_id)
    return _issued(row, secret)


@router.get("/ingest-keys", response_model=List[KeyOut])
def list_keys(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """The workspace's ingest keys, without their secrets."""
    return [_out(row) for row in IngestKeyService(db).list(current_user.tenant_id)]


@router.delete("/ingest-keys/{key_id}", response_model=KeyOut)
def revoke_key(
    key_id: int,
    confirm_password: Optional[str] = Header(None, alias=CONFIRM_HEADER),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """Revoke an ingest key. The key stops working at once and cannot be restored."""
    require_password(current_user, confirm_password)
    try:
        row = IngestKeyService(db).revoke(current_user.tenant_id, key_id)
    except IngestKeyNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    logger.info("Revoked ingest key %s in workspace %s", row.prefix, row.tenant_id)
    return _out(row)


@router.post("/ingest-keys/{key_id}/rotate", response_model=IssuedKey)
def rotate_key(
    key_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """Replace a key's secret, and answer with the new one once."""
    try:
        row, secret, address = IngestKeyService(db).rotate(
            current_user.tenant_id, key_id, user_id=current_user.id
        )
    except IngestKeyNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    logger.info("Rotated ingest key %s in workspace %s", row.prefix, row.tenant_id)
    return _issued(row, secret)


@router.put("/ingest-keys/{key_id}/feed", response_model=KeyOut)
def set_feed(
    key_id: int,
    payload: FeedRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """Point a key at a calendar feed, or clear it. The URL is checked before it is stored."""
    try:
        row = IngestKeyService(db).set_feed(current_user.tenant_id, key_id, payload.feed_url)
    except IngestKeyNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except IngestKeyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _out(row)


# --- inbound ---------------------------------------------------------------

@contextmanager
def _resolved_workspace(db: Session, secret: Optional[str]):
    """
    Resolve the key, confine the session to its workspace, and put the request's
    tenant back afterwards.

    The key lookup has to read across workspaces - the workspace is what it is
    finding - and everything after it must not. Restoring the previous value on
    the way out keeps one request's tenant from becoming the next one's.
    """
    resolved = IngestKeyService(db).resolve(secret)
    if resolved is None:
        raise _refuse()
    previous = get_tenant_id()
    set_tenant_id(resolved.tenant_id)
    apply_tenant_context(db)
    try:
        yield resolved
    finally:
        set_tenant_id(previous)
        apply_tenant_context(db)


def _refuse_without_activity(tenant_id: int, db: Session) -> None:
    """
    Capture is the activity module, and this route has no user to ask.

    Every other route learns the workspace from a token and checks the module in
    a dependency. A forwarded email arrives with a workspace key and no user, so
    the check happens here, once the key has named the workspace.
    """
    from app.services.module_service import is_enabled

    if not is_enabled(db, tenant_id, "activity"):
        raise HTTPException(
            status_code=404,
            detail="This workspace does not have the Activity capture module.",
        )


def _html_to_text(html: str) -> str:
    return _HTML_TAG.sub(" ", html or "").replace("&nbsp;", " ").strip()


@router.post("/ingest/email")
async def ingest_email(request: Request, db: Session = Depends(get_identity_db)):
    """
    A forwarded email, from a provider or a script.

    Accepts a provider-style JSON body or the raw message itself. The key is in
    ``X-Ingest-Key``, or, when a provider posts a forwarded message, the local
    part of the recipient address - which is the key.
    """
    raw = await request.body()
    if len(raw) > MAX_INBOUND_BYTES:
        raise HTTPException(status_code=413, detail="That message is too large to ingest.")

    header_key = request.headers.get("x-ingest-key")
    payload: Dict[str, Any] = {}
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        try:
            payload = json.loads(raw or b"{}")
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=422, detail="That body is not valid JSON.") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="That body is not a JSON object.")

    recipient = payload.get("to") or payload.get("recipient") or payload.get("envelope_to")
    if isinstance(recipient, list):
        recipient = recipient[0] if recipient else None
    address_key = address_prefix(str(recipient)) if recipient else None
    secret = header_key or address_key
    if not secret:
        raise _refuse()

    if payload:
        body = payload.get("text") or payload.get("body") or ""
        if not body and payload.get("html"):
            body = _html_to_text(str(payload["html"]))
        sender = payload.get("from") or payload.get("sender")
        participants = []
        if sender:
            participants.append({"address": str(sender), "role": "from"})
        for field in ("to", "cc"):
            value = payload.get(field)
            if isinstance(value, str):
                participants.append({"address": value, "role": field})
            elif isinstance(value, list):
                participants.extend({"address": str(v), "role": field} for v in value)
        item = {
            "channel": "email",
            "direction": "inbound",
            "occurred_at": payload.get("date") or payload.get("received_at"),
            "subject": payload.get("subject"),
            "body": body or (payload.get("subject") or "(no body)"),
            "participants": participants or None,
            "thread_key": payload.get("thread_id"),
            "external_id": payload.get("message_id") or payload.get("id"),
        }
        if isinstance(item["occurred_at"], str):
            from email.utils import parsedate_to_datetime

            try:
                item["occurred_at"] = parsedate_to_datetime(item["occurred_at"])
            except (TypeError, ValueError):
                item["occurred_at"] = None
    else:
        try:
            item = parse_email(raw.decode("utf-8", "replace"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    with _resolved_workspace(db, secret) as resolved:
        _refuse_without_activity(resolved.tenant_id, db)
        row, created = _capture_email(db, item)
    return {"id": row.id, "created": created, "channel": row.channel, "contact_id": row.contact_id}


def _capture_email(db: Session, item: Dict[str, Any]):
    try:
        return ActivityService(db).capture(
            tenant_id=_tenant_of(db),
            channel=item["channel"],
            body=item["body"],
            occurred_at=item.get("occurred_at"),
            direction=item.get("direction", "inbound"),
            subject=item.get("subject"),
            participants=item.get("participants"),
            thread_key=item.get("thread_key"),
            external_id=item.get("external_id"),
        )
    except ActivityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/ingest/calendar")
async def ingest_calendar(request: Request, db: Session = Depends(get_identity_db)):
    """A calendar export posted by a script, or the body of a feed."""
    secret = request.headers.get("x-ingest-key")
    if not secret:
        raise _refuse()

    raw = await request.body()
    if len(raw) > MAX_INBOUND_BYTES:
        raise HTTPException(status_code=413, detail="That calendar is too large to ingest.")
    try:
        events = parse_ics(raw.decode("utf-8", "replace"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    stored = []
    with _resolved_workspace(db, secret) as resolved:
        _refuse_without_activity(resolved.tenant_id, db)
        service = ActivityService(db)
        try:
            for event in events:
                row, created = service.capture(
                    tenant_id=_tenant_of(db),
                    channel=event["channel"],
                    body=event["body"],
                    occurred_at=event.get("occurred_at"),
                    direction=event.get("direction", "internal"),
                    subject=event.get("subject"),
                    participants=event.get("participants"),
                    thread_key=event.get("thread_key"),
                    external_id=event.get("external_id"),
                )
                stored.append({"id": row.id, "created": created, "subject": row.subject})
        except ActivityError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"stored": stored}


def _tenant_of(db: Session) -> int:
    from app.core.context import get_tenant_id

    tenant_id = get_tenant_id()
    if not tenant_id:
        # _resolve always sets it; this is the guard that says so out loud
        # rather than writing a row with no workspace.
        raise HTTPException(status_code=401, detail="A valid ingest key is required.")
    return tenant_id
