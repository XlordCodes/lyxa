# app/services/mailbox_sync.py
"""
Module: Mailbox Sync
Context: What a connected mailbox puts on a contact's timeline.

A mail message becomes an activity, because that is what a timeline already is:
one list of what happened with this customer, whatever carried it. The channel
says "email", the thread key is the provider's conversation id, and the external
id is the provider's message id under this mailbox - which is what makes a second
sync a no-op instead of a duplicate.

A message whose sender matches no contact is still kept, with no contact on it.
Losing a customer's mail because the address was typed differently is worse than
an activity that somebody can attach later.
"""

from datetime import datetime, timezone
from typing import Dict, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.activity import Activity
from app.models.crm import Contact
from app.models.mailbox_connection import MailboxConnection
from app.services import mailbox_connect
from app.services.mailbox_provider import MailboxProvider

#: activities.external_id is 255 characters, and a provider id is not ours to bound.
EXTERNAL_ID_MAX = 255


def _contact_for(db: Session, tenant_id: int, address: str) -> Optional[Contact]:
    """The live contact whose email is this address, however either side spells it."""
    if not address:
        return None
    return (
        db.query(Contact)
        .filter(
            Contact.tenant_id == tenant_id,
            Contact.deleted_at.is_(None),
            func.lower(Contact.email) == address.strip().lower(),
        )
        .first()
    )


def sync(db: Session, mailbox: MailboxConnection, provider: MailboxProvider) -> Dict[str, int]:
    """
    Read the mailbox since the last sync and put each message on a timeline.

    The access token is refreshed first if it is due, so an expired token is a
    refresh rather than a failed read. A refusal from the provider is not caught
    here: it lands on the connection in `access_token`, and the route reports the
    connection rather than a 500.
    """
    token, _refreshed = mailbox_connect.access_token(db, mailbox, provider)
    messages = provider.fetch_messages(token, mailbox.last_synced_at)

    created = 0
    skipped = 0
    unmatched = 0
    for message in messages:
        external_id = f"mailbox:{mailbox.id}:{message.provider_id}"[:EXTERNAL_ID_MAX]
        already = (
            db.query(Activity.id)
            .filter(Activity.tenant_id == mailbox.tenant_id, Activity.external_id == external_id)
            .first()
        )
        if already is not None:
            skipped += 1
            continue

        contact = _contact_for(db, mailbox.tenant_id, message.from_address)
        if contact is None:
            unmatched += 1

        db.add(
            Activity(
                tenant_id=mailbox.tenant_id,
                channel="email",
                direction="inbound",
                occurred_at=message.sent_at,
                subject=(message.subject or "")[:500] or None,
                body=message.body_text or "",
                participants=[message.from_address, *message.to_addresses],
                thread_key=(message.thread_id or "")[:255] or None,
                external_id=external_id,
                contact_id=contact.id if contact is not None else None,
            )
        )
        created += 1

    mailbox.last_synced_at = datetime.now(timezone.utc)
    mailbox.status = "connected"
    mailbox.last_error = None
    db.add(mailbox)
    db.commit()
    return {"created": created, "skipped": skipped, "unmatched": unmatched}
