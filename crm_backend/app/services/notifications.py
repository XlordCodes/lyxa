# app/services/notifications.py
"""
Writing a notification without ever failing the thing it describes.

A notification is bookkeeping about work that has already been committed. If
writing it fails, the campaign still sent, the import still rolled back, the
invoice email still failed - the only loss is a row on somebody's bell. So
``notify`` runs on its own session, in its own transaction, after the caller's
work is committed, and swallows everything.

Its own session is what makes that true rather than a promise: there is no
shared transaction for a failed insert to poison, and a notification error
cannot roll back a send that already happened.
"""

import logging
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.notification import Notification

logger = logging.getLogger(__name__)


def _session_for(tenant_id: int) -> Session:
    """
    A fresh session that runs as exactly this tenant.

    A Celery worker has no request context, so the session's tenant setting
    starts empty and the RLS policy would refuse the insert. Setting it here
    means the row is written under the same rule every other write follows,
    instead of needing a bypass.
    """
    session = SessionLocal()
    session.execute(
        text("SELECT set_config('app.current_tenant', :value, true)"),
        {"value": str(tenant_id)},
    )
    return session


def notify(
    *,
    tenant_id: Optional[int],
    user_ids: Iterable[int],
    kind: str,
    title: str,
    body: Optional[str] = None,
    link: Optional[str] = None,
    dedupe_key: Optional[str] = None,
    session: Optional[Session] = None,
) -> bool:
    """
    Tell these people that this happened. Returns whether anything new was
    written, and never raises: False means every recipient already had this key
    or the write failed.

    ``dedupe_key`` makes the event idempotent per workspace: a second write with
    the same key is dropped by the unique index rather than raising, so a retried
    task does not ring the bell twice.
    """
    recipients = {int(uid) for uid in user_ids if uid}
    if not tenant_id or not recipients:
        return False

    own_session = session is None
    db = session if session is not None else _session_for(tenant_id)
    try:
        written = 0
        for user_id in recipients:
            # One savepoint per person: a dedupe key that has already been used
            # for this recipient drops that one row, not the whole batch. A
            # workspace-wide alert shares one key, and rolling the batch back
            # over it wrote nothing for anybody.
            savepoint = db.begin_nested()
            try:
                db.add(
                    Notification(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        kind=kind,
                        title=title,
                        body=body,
                        link=link,
                        dedupe_key=dedupe_key,
                    )
                )
                savepoint.commit()
                written += 1
            except IntegrityError:
                # Already on this person's bell: the point of the key.
                savepoint.rollback()
        db.commit()
        return written > 0
    except Exception as exc:  # noqa: BLE001 - never fail the caller's work
        db.rollback()
        logger.error(
            "notification not written: %s (kind=%s tenant=%s)",
            type(exc).__name__,
            kind,
            tenant_id,
        )
        return False
    finally:
        if own_session:
            db.close()


def workspace_admins(db: Session, tenant_id: int) -> list[int]:
    """The people who can act on a workspace-level problem."""
    rows = db.execute(
        text(
            """
            SELECT u.id
            FROM users u
            JOIN roles r ON r.id = u.role_id
            WHERE u.tenant_id = :tenant_id AND r.name = 'admin'
            """
        ),
        {"tenant_id": tenant_id},
    ).all()
    return [row[0] for row in rows]


def list_for(db: Session, *, tenant_id: int, user_id: int, limit: int = 20, before: Optional[int] = None):
    """Newest first, and only ever the caller's own rows."""
    query = db.query(Notification).filter(
        Notification.tenant_id == tenant_id, Notification.user_id == user_id
    )
    if before:
        query = query.filter(Notification.id < before)
    return query.order_by(Notification.id.desc()).limit(limit).all()


def unread_count(db: Session, *, tenant_id: int, user_id: int) -> int:
    """How many of this person's notifications are still unread."""
    return (
        db.query(Notification)
        .filter(
            Notification.tenant_id == tenant_id,
            Notification.user_id == user_id,
            Notification.read_at.is_(None),
        )
        .count()
    )


def mark_read(db: Session, *, tenant_id: int, user_id: int, notification_id: int) -> bool:
    """
    Mark one of the caller's own notifications read.

    Someone else's row is not found rather than forbidden: a 403 would confirm
    that the id exists in this workspace.
    """
    row = (
        db.query(Notification)
        .filter(
            Notification.id == notification_id,
            Notification.tenant_id == tenant_id,
            Notification.user_id == user_id,
        )
        .first()
    )
    if row is None:
        return False
    if row.read_at is None:
        row.read_at = datetime.now(timezone.utc)
        db.commit()
    return True


def mark_all_read(db: Session, *, tenant_id: int, user_id: int) -> int:
    """Mark this person's unread notifications read, and answer how many that was."""
    updated = (
        db.query(Notification)
        .filter(
            Notification.tenant_id == tenant_id,
            Notification.user_id == user_id,
            Notification.read_at.is_(None),
        )
        .update({Notification.read_at: datetime.now(timezone.utc)}, synchronize_session=False)
    )
    db.commit()
    return int(updated or 0)


# --- The events -------------------------------------------------------------
#
# Each helper below is the wording for one thing that happened. They live here
# rather than at the call site so the same event reads the same way whoever
# raised it, and so the tests can assert the words a person sees.


def campaign_finished(db: Session, job) -> bool:
    """A campaign stopped: every message sent, some failed, or none sent."""
    name = getattr(job, "name", None) or f"Campaign #{job.id}"
    if job.status == "failed":
        kind, title = "campaign_failed", f"{name} failed"
        body = "No message in this campaign was sent."
    elif job.status == "held":
        # Not a failure: the per-minute limit stopped the whole list, and the
        # report says which numbers and why. Saying "failed" here would send
        # somebody looking for a broken number.
        kind, title = "campaign_finished", f"{name} was held back"
        body = (
            "Every message waited out the per-minute limit for its number and was held. "
            "The campaign report names each one."
        )
    elif job.status == "partial":
        kind, title = "campaign_finished", f"{name} finished with failures"
        body = "Some messages were not delivered. The campaign report has the reason for each one."
    else:
        kind, title = "campaign_finished", f"{name} finished"
        body = "Every message in this campaign was sent."

    creator = getattr(job, "created_by", None)
    recipients = [creator] if creator else workspace_admins(db, job.tenant_id)
    return notify(
        session=db,
        tenant_id=job.tenant_id,
        user_ids=recipients,
        kind=kind,
        title=title,
        body=body,
        link="/campaigns",
        # One campaign stops once; a retried task must not ring the bell again.
        dedupe_key=f"campaign:{job.id}:{job.status}",
    )


def invoice_email_failed(db: Session, email_job, reason: str) -> bool:
    """An invoice email the provider refused. The invoice row already says so."""
    context = email_job.context or {}
    invoice_id = context.get("invoice_id") if isinstance(context, dict) else None
    if not invoice_id:
        return False
    return notify(
        session=db,
        tenant_id=email_job.tenant_id,
        user_ids=workspace_admins(db, email_job.tenant_id),
        kind="invoice_email_failed",
        title="The invoice email did not send",
        body=f"Invoice #{invoice_id}: {reason}",
        link="/finance",
        dedupe_key=f"invoice-email:{email_job.id}",
    )


def whatsapp_credentials_rejected(
    db: Session, *, tenant_id: int, number: str, provider_code: Optional[str]
) -> bool:
    """
    The provider refused a send because of the credentials, not the message.

    It says what was observed - the provider rejected these credentials, and its
    own code - rather than diagnosing the account as disconnected, which a 401
    does not establish. One row per workspace per number, however many messages
    failed on it.
    """
    code = provider_code or "no code given"
    return notify(
        session=db,
        tenant_id=tenant_id,
        user_ids=workspace_admins(db, tenant_id),
        kind="whatsapp_credentials_rejected",
        title="WhatsApp rejected the credentials for this number",
        body=(
            f"The provider answered {code} for {number}. Messages will keep failing "
            "until the credentials in Settings are replaced."
        ),
        link="/settings",
        dedupe_key=f"whatsapp-credentials:{number}",
    )


def bulk_import_failed(db: Session, *, tenant_id: int, user_id: int, received: int) -> bool:
    """A lead import rolled back. Nothing was applied, and the person who sent it
    gets a durable record of that."""
    return notify(
        session=db,
        tenant_id=tenant_id,
        user_ids=[user_id],
        kind="import_failed",
        title="The lead import failed",
        body=f"None of the {received} rows were imported. Nothing was applied.",
        link="/leads",
    )


def bell_has(session: Session, tenant_id: int, dedupe_key: str) -> int:
    """How many people already have this exact alert. 0 means nothing landed."""
    return int(
        session.execute(
            text(
                "SELECT count(*) FROM notifications "
                "WHERE tenant_id = :tenant AND dedupe_key = :key"
            ),
            {"tenant": tenant_id, "key": dedupe_key},
        ).scalar()
        or 0
    )
