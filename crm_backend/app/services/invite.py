# app/services/invite.py
"""
An invitation that expires, and the password that never travels through a chat.

The shape is the same as the password reset, for the same reasons: a random
token, only its hash stored, single use, expiring, and an accept step that
creates the account only when somebody actually uses the link.

What is different: the invited address and role are chosen by an admin, so the
row carries them, and accepting has to check that the address is still free -
somebody may have been added directly in the meantime.
"""

from app.core.errors import Refusal
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.invite import Invite

logger = logging.getLogger(__name__)


def ttl_hours() -> int:
    """How long an invitation stays usable, read per call so a deployment can change it."""
    return int(settings.INVITE_TTL_HOURS or 168)


def hash_token(token: str) -> str:
    """What is stored for a token: the token itself never is."""
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def mint(
    db: Session,
    *,
    tenant_id: int,
    email: str,
    role_id: int,
    created_by: Optional[int] = None,
) -> Tuple[str, Invite]:
    """
    Create an invite and return the token once, for the email only.

    Any earlier unused invite for the same address in this workspace is retired
    first: two live links to the same person is one more link to leak.
    """
    db.query(Invite).filter(
        Invite.tenant_id == tenant_id,
        Invite.email == email.lower(),
        Invite.used_at.is_(None),
    ).delete(synchronize_session=False)

    token = secrets.token_urlsafe(32)
    row = Invite(
        tenant_id=tenant_id,
        email=email.lower(),
        role_id=role_id,
        token_hash=hash_token(token),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=ttl_hours()),
        created_by=created_by,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return token, row


def find(db: Session, token: str) -> Optional[Invite]:
    """The invite this token names, if it is still unused. Constant-time compare."""
    if not token:
        return None
    candidate = hash_token(token)
    for row in db.query(Invite).filter(Invite.used_at.is_(None)).all():
        if hmac.compare_digest(row.token_hash, candidate):
            return row
    return None


def is_expired(row: Invite, now: Optional[datetime] = None) -> bool:
    """Whether the invitation has run out. A stored naive timestamp is read as UTC."""
    moment = now or datetime.now(timezone.utc)
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires <= moment


def accept(db: Session, token: str, *, name: str, password: str):
    """
    Turn an invitation into an account, once.

    Raises ``ValueError`` with one message for unknown, expired and used tokens,
    so the endpoint cannot be used to test whether a token was ever real.
    """
    from app.authentication import hashing
    from app.models.auth import User

    row = find(db, token)
    if row is None or is_expired(row):
        raise Refusal("That invitation is no longer usable. Ask for a new one.")

    existing = db.query(User).filter(User.email == row.email).first()
    if existing is not None:
        raise Refusal(
            "An account with that address already exists. Sign in, or reset its password."
        )

    now = datetime.now(timezone.utc)
    row.used_at = now
    user = User(
        name=name.strip() or row.email.split("@")[0],
        email=row.email,
        tenant_id=row.tenant_id,
        role_id=row.role_id,
        hashed_password=hashing.hash_password(password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    logger.info(
        "invitation accepted",
        extra={"user_id": user.id, "tenant_id": user.tenant_id},
    )
    return user
