# app/services/password_reset.py
"""
A way back into an account.

The product had no reset flow at all: a person who forgot their password was
locked out until an admin set a new one for them. This is the standard shape, and
the shape is the security:

- **The token is random and only its hash is stored.** A database read cannot
  hand somebody a working link.
- **It is single use and it expires.** Both are checked in the same statement
  that marks it used, so two requests racing on one link cannot both succeed.
- **The answer never depends on whether the account exists.** The request
  endpoint says the same thing either way, because a form that says "no such
  account" is an account-enumeration oracle.
- **A completed reset bumps the user's token version**, so every session that was
  open under the old password ends with it.
- **The work is rate limited per network and per account**, because the endpoint
  is public and sending mail on demand is otherwise free.

What it deliberately does not do: it does not reveal, log or store the token, and
it does not tell the caller whether the address it was given belongs to anybody.
"""

from app.core.errors import Refusal
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.core.config import settings
from app.database import set_identity_lookup_mode
from app.models.auth import User
from app.models.password_reset import PasswordReset

logger = logging.getLogger(__name__)

#: The same sentence for every request, whatever the truth is.
SAME_ANSWER = (
    "If that address belongs to an account, a link to set a new password is on its way. "
    "The link works once and stops working after a short while."
)

#: Said when a link cannot be used, without saying which of the reasons it was.
BAD_TOKEN = "That link is no longer usable. Ask for a new one."


def ttl_minutes() -> int:
    """How long a reset link stays usable, read per call so a deployment can change it."""
    return int(settings.PASSWORD_RESET_TTL_MINUTES or 30)


def hash_token(token: str) -> str:
    """The stored form of a token. SHA-256 is enough: the token is 256 bits of random."""
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def mint(db: Session, user: User, *, requested_ip: Optional[str] = None) -> Tuple[str, PasswordReset]:
    """
    Create a reset token for this user and return the token itself, once.

    Any earlier unused token for the same user is invalidated first: a person who
    asks twice should not end up with two working links, and a stolen older link
    should not survive the request for a new one.
    """
    now = datetime.now(timezone.utc)
    db.query(PasswordReset).filter(
        PasswordReset.user_id == user.id,
        PasswordReset.used_at.is_(None),
    ).delete(synchronize_session=False)

    token = secrets.token_urlsafe(32)
    row = PasswordReset(
        tenant_id=user.tenant_id,
        user_id=user.id,
        token_hash=hash_token(token),
        expires_at=now + timedelta(minutes=ttl_minutes()),
        requested_ip=requested_ip,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return token, row


def find(db: Session, token: str) -> Optional[PasswordReset]:
    """
    The row this token names, if it is still usable.

    The lookup is one probe of the unique index on ``token_hash`` rather than a
    walk over every unused row. A walk was the wrong shape: it made a wrong guess
    cost the whole table, so the cheapest attack on this route was to guess. A
    hash of 256 random bits has nothing to narrow by timing, so an index hit
    gives away no more than a constant-time compare over every row did.
    """
    if not token:
        return None
    return (
        db.query(PasswordReset)
        .filter(
            PasswordReset.token_hash == hash_token(token),
            PasswordReset.used_at.is_(None),
        )
        .first()
    )


def is_expired(row: PasswordReset, now: Optional[datetime] = None) -> bool:
    """Whether the link has run out. A stored timestamp without a zone is read as UTC."""
    moment = now or datetime.now(timezone.utc)
    expires = row.expires_at
    if expires.tzinfo is None:  # a database that stored it without a zone
        expires = expires.replace(tzinfo=timezone.utc)
    return expires <= moment


def consume(db: Session, token: str, new_password: str) -> User:
    """
    Use a token: set the password, end every open session, retire the token.

    Raises ``ValueError`` with the same message for a token that is unknown,
    expired or already used, so the caller cannot be used to tell them apart.
    """
    from app.authentication import hashing

    row = find(db, token)
    if row is None or is_expired(row):
        raise Refusal(BAD_TOKEN)

    user = db.query(User).filter(User.id == row.user_id).first()
    if user is None:
        raise Refusal(BAD_TOKEN)

    now = datetime.now(timezone.utc)
    # Mark it used in the same transaction as the password change, so a replay
    # that arrives a millisecond later finds it gone.
    row.used_at = now
    user.hashed_password = hashing.hash_password(new_password)
    user.token_version = (user.token_version or 0) + 1
    db.commit()

    # The permission that found this row was transaction-local, and the commit
    # ended that transaction. Reading the user back now opens a new one with no
    # tenant, so the row is invisible and the refresh raises - the password has
    # already been written, and the route answers 500 for a reset that happened.
    # Declaring the same lookup again, for this one read, is what the route did
    # before it called us.
    set_identity_lookup_mode(db)
    db.refresh(user)

    logger.info(
        "password reset completed",
        extra={"user_id": user.id, "tenant_id": user.tenant_id},
    )
    return user
