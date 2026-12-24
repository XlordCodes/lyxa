# app/services/email_verification.py
"""
Proving the address is the person's.

A signup proves nothing about the address somebody typed: a typo means an
invoice goes to a stranger, and an address nobody owns means a password reset
goes nowhere. The token names the address it was minted for, so verifying an
address the account no longer uses is refused rather than silently accepted.

The token is signed, not stored: there is nothing to leak from a table, and the
only state that matters is the column on the user row.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

import jwt
from sqlalchemy.orm import Session

from app.core.config import settings

PURPOSE = "verify_email"

#: How long the link works. Long enough to survive a day away from the inbox,
#: short enough that an old forwarded mail is not a permanent key.
TOKEN_LIFETIME = timedelta(days=2)

#: How long a new account may sign in before it has to prove its address.
GRACE = timedelta(days=7)


def mint(user) -> str:
    """A signed verification token for this user's address."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.email,
        "id": user.id,
        "purpose": PURPOSE,
        "iat": int(now.timestamp()),
        "exp": int((now + TOKEN_LIFETIME).timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def read(token: str) -> Optional[dict]:
    """The token's claims, or None when it is not ours, expired, or not for this."""
    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except jwt.InvalidTokenError:
        return None
    if payload.get("purpose") != PURPOSE:
        return None
    return payload


def verify(db: Session, token: str) -> Tuple[bool, str]:
    """
    Mark the address verified. Returns (ok, reason).

    A token minted for an address the account no longer has is refused: it
    proves a mailbox, and that mailbox is no longer the one on the account.
    """
    from app.database import set_identity_lookup_mode
    from app.models.auth import User

    payload = read(token)
    if payload is None:
        return False, "This link is not valid any more. Ask for a new one."

    # The link is clicked with no session, so there is no tenant in scope yet
    # and the users policy would hide every row: a valid link would be refused
    # as invalid. The lookup is the identity step, so it declares itself, the
    # same way the bearer-token lookup does, and the tenant it finds is applied
    # before anything is written.
    set_identity_lookup_mode(db)
    user = db.query(User).filter(User.id == payload.get("id")).first()
    if user is None or (user.email or "").lower() != (payload.get("sub") or "").lower():
        return False, "This link is not valid any more. Ask for a new one."

    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(timezone.utc)
        db.commit()
    return True, "Your address is verified."


def mark_verified(db: Session, user) -> None:
    """Record the address as verified, keeping the first time if it already was."""
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(timezone.utc)
        db.commit()


def sign_in_refused(user) -> Optional[str]:
    """
    Why this account may not sign in yet, or None.

    An account that never proved its address has a week from creation. After
    that, the address has to be proven: an unproven address is where a password
    reset and an invoice go, and neither belongs to a stranger.
    """
    if user.email_verified_at is not None:
        return None
    created = user.created_at
    if created is None:
        return None
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - created <= GRACE:
        return None
    return (
        "This account has not confirmed its email address. Check your inbox for the "
        "link, or ask for a new one, then sign in again."
    )
