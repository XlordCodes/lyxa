# app/services/mailbox_connect.py
"""
Module: Mailbox Connect
Context: The three moves a provider sign-in makes, kept out of the routes so each
one can be tested on its own.

Start: mint a state, store its hash against the workspace, hand back the URL.
Finish: spend the state once, exchange the code, store the tokens encrypted.
Refresh: get a new access token before a read, and if the provider refuses, say so
on the connection rather than throwing.

The state is the security of the callback. A callback arrives with no session
and no header a stranger could not forge, so the only thing that ties it to a
workspace is the ticket we minted, and the only thing that stops a replay is the
row being spent the first time it is presented.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.models.mailbox_connection import MailboxConnection
from app.models.mailbox_oauth_state import MailboxOAuthState
from app.services.mailbox_provider import MailboxProvider, MailboxRefused, TokenSet

#: How long a sign-in link is good for. Long enough to finish a sign-in, short
#: enough that a link left in a browser history is not a standing ticket.
STATE_LIFETIME = timedelta(minutes=15)

#: Refresh this long before the token actually expires, so a read that starts a
#: second before the boundary does not fail at the provider.
EXPIRY_SKEW = timedelta(seconds=60)


class StateRefused(Exception):
    """The state was unknown, another workspace's, expired, or already spent."""


def _hash(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def start(db: Session, tenant_id: int, provider: MailboxProvider, user_id: Optional[int]) -> str:
    """Mint a state for this workspace and return the URL to send the person to."""
    state = secrets.token_urlsafe(32)
    db.add(
        MailboxOAuthState(
            tenant_id=tenant_id,
            provider=provider.name,
            state_hash=_hash(state),
            created_by=user_id,
            expires_at=datetime.now(timezone.utc) + STATE_LIFETIME,
        )
    )
    db.commit()
    return provider.authorize_url(state)


def spend(db: Session, tenant_id: int, provider: MailboxProvider, state: str) -> None:
    """
    Spend the state, or refuse.

    Every way of being wrong answers the same: a state from another workspace, a
    state that never existed, one that expired, one already used. The caller
    learns that this sign-in cannot be completed, and nothing about whose it was.
    """
    row = (
        db.query(MailboxOAuthState)
        .filter(
            MailboxOAuthState.state_hash == _hash(state),
            MailboxOAuthState.tenant_id == tenant_id,
            MailboxOAuthState.provider == provider.name,
        )
        .with_for_update()
        .first()
    )
    now = datetime.now(timezone.utc)
    if row is None or row.used_at is not None or row.expires_at <= now:
        raise StateRefused("That sign-in link is no longer usable.")

    row.used_at = now
    db.add(row)
    db.commit()


def _apply(mailbox: MailboxConnection, tokens: TokenSet) -> None:
    """Store what the provider gave us, encrypted, and clear any previous refusal."""
    mailbox.access_token = tokens.access_token
    if tokens.refresh_token:
        # A provider that rotates hands back a new refresh token; the old one
        # stops working, so keeping it would break the next refresh.
        mailbox.refresh_token = tokens.refresh_token
    if tokens.scopes:
        mailbox.scopes = tokens.scopes[:500]
    mailbox.expires_at = tokens.expires_at
    mailbox.status = "connected"
    mailbox.last_error = None


def finish(
    db: Session,
    tenant_id: int,
    provider: MailboxProvider,
    state: str,
    code: str,
    user_id: Optional[int],
) -> MailboxConnection:
    """
    Spend the state and connect the mailbox.

    An address already connected in this workspace is updated rather than
    duplicated: signing in again is how somebody fixes a mailbox that stopped
    working, and it must not leave two rows syncing the same inbox.
    """
    spend(db, tenant_id, provider, state)
    tokens = provider.exchange_code(code)
    address = (tokens.address or "").strip().lower()
    if not address:
        raise MailboxRefused("The provider did not say which mailbox this is.")

    mailbox = (
        db.query(MailboxConnection)
        .filter(
            MailboxConnection.tenant_id == tenant_id,
            MailboxConnection.address == address,
            MailboxConnection.deleted_at.is_(None),
        )
        .first()
    )
    if mailbox is None:
        mailbox = MailboxConnection(
            tenant_id=tenant_id,
            provider=provider.name,
            address=address,
            created_by=user_id,
        )
    _apply(mailbox, tokens)
    db.add(mailbox)
    db.commit()
    db.refresh(mailbox)
    return mailbox


def access_token(
    db: Session, mailbox: MailboxConnection, provider: MailboxProvider
) -> Tuple[str, bool]:
    """
    The token to read with, and whether it had to be refreshed.

    A refusal is not an exception here: it is the connection saying it needs
    somebody to sign in again, which is a state the screen shows. A mailbox that
    silently stops syncing is the failure this exists to avoid.
    """
    now = datetime.now(timezone.utc)
    fresh_enough = mailbox.expires_at is not None and mailbox.expires_at - EXPIRY_SKEW > now
    if fresh_enough:
        return mailbox.access_token, False

    try:
        tokens = provider.refresh(mailbox.refresh_token)
    except MailboxRefused as refused:
        mailbox.status = "error"
        mailbox.last_error = str(refused)[:200]
        db.add(mailbox)
        db.commit()
        raise

    _apply(mailbox, tokens)
    db.add(mailbox)
    db.commit()
    db.refresh(mailbox)
    return mailbox.access_token, True
