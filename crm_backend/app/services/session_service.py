# app/services/session_service.py
"""
The rows behind the tokens.

A sign-in writes one row and puts its jti in the token. From then on the row is
what makes a token endable: revoking it stops the next request that presents
that token, without touching the person's password or their other devices.

A token minted before this table existed carries no jti and keeps working until
it expires. That is deliberate: it is a few hours of grandfathered tokens
against signing every open session in the product out on deploy day.
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import Header
from sqlalchemy.orm import Session

#: How often a request may write last_seen_at for one session. Writing it on
#: every request would turn a read path into a write path for no new
#: information: the list is useful to the minute, not to the millisecond.
TOUCH_INTERVAL = timedelta(minutes=1)


def new_jti() -> str:
    """A fresh session id: the value that goes in the token and names the row."""
    return uuid.uuid4().hex


def start(
    db: Session,
    *,
    tenant_id: int,
    user_id: int,
    jti: str,
    expires_at: datetime,
    user_agent: Optional[str] = None,
    ip_address: Optional[str] = None,
):
    """Record one sign-in. Called from the login endpoint, after the password is accepted."""
    from app.models.session import UserSession

    row = UserSession(
        tenant_id=tenant_id,
        user_id=user_id,
        jti=jti,
        user_agent=(user_agent or "")[:1000] or None,
        ip_address=(ip_address or "")[:64] or None,
        expires_at=expires_at,
        last_seen_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def active(db: Session, jti: str) -> bool:
    """
    Whether a token with this jti may still be used.

    An unknown jti is refused rather than allowed: the only tokens carrying one
    were minted by this code, and a jti that is not in the table means the row
    was deleted or the token was made up.
    """
    from app.models.session import UserSession

    row = db.query(UserSession).filter(UserSession.jti == jti).first()
    if row is None or row.revoked_at is not None:
        return False
    if row.expires_at is not None and row.expires_at <= datetime.now(timezone.utc):
        return False
    return True


def touch(db: Session, jti: str) -> None:
    """
    Record that this session was used, at most once per TOUCH_INTERVAL.

    A revoked session and an unknown jti are both left alone: there is nothing to
    keep alive, and a revoked row's last_seen_at must not keep moving.
    """
    from app.models.session import UserSession

    now = datetime.now(timezone.utc)
    row = db.query(UserSession).filter(UserSession.jti == jti).first()
    if row is None or row.revoked_at is not None:
        return
    if row.last_seen_at and now - row.last_seen_at < TOUCH_INTERVAL:
        return
    row.last_seen_at = now
    db.commit()


def list_for(db: Session, *, tenant_id: int, user_id: int) -> List["object"]:
    """This person's sessions, newest first, revoked ones included so the list explains itself."""
    from app.models.session import UserSession

    return (
        db.query(UserSession)
        .filter(UserSession.tenant_id == tenant_id, UserSession.user_id == user_id)
        .order_by(UserSession.created_at.desc())
        .all()
    )


def revoke(db: Session, *, tenant_id: int, user_id: int, session_id: int) -> bool:
    """
    End one session. Someone else's session id is a miss, not a forbidden: the
    caller has no business knowing whether that row exists.
    """
    from app.models.session import UserSession

    row = (
        db.query(UserSession)
        .filter(
            UserSession.id == session_id,
            UserSession.tenant_id == tenant_id,
            UserSession.user_id == user_id,
        )
        .first()
    )
    if row is None:
        return False
    if row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return True


def revoke_others(db: Session, *, tenant_id: int, user_id: int, keep_jti: Optional[str]) -> int:
    """End every other session this person has. The one they are using stays."""
    from app.models.session import UserSession

    query = db.query(UserSession).filter(
        UserSession.tenant_id == tenant_id,
        UserSession.user_id == user_id,
        UserSession.revoked_at.is_(None),
    )
    if keep_jti:
        query = query.filter(UserSession.jti != keep_jti)
    now = datetime.now(timezone.utc)
    ended = 0
    for row in query.all():
        row.revoked_at = now
        ended += 1
    db.commit()
    return ended


def expires_at_for(minutes: int) -> datetime:
    """The moment a session started now runs out, as an aware UTC datetime."""
    return datetime.now(timezone.utc) + timedelta(minutes=minutes)


def current_jti(authorization: Optional[str] = Header(default=None)) -> Optional[str]:
    """
    The jti of the token this request arrived with, for marking the row "current".

    Read-only and never trusted for a decision: the authority check is
    get_current_user's, which verifies the row is open.
    """
    return _jti_from(authorization)


def _jti_from(authorization: Optional[str]) -> Optional[str]:
    import jwt

    from app.core.config import settings

    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except jwt.InvalidTokenError:
        return None
    return payload.get("jti")


def issue_access_token(db: Session, *, user, user_agent=None, ip_address=None) -> str:
    """
    Mint a token, record the session behind it, and return the token.

    One place for this, because the sign-in route and the second-factor route
    both end here, and a session row that one of them forgot to write would be a
    token that cannot be ended from the settings screen.
    """
    from app.core.config import settings

    # Imported here: app.authentication.router imports this module.
    from app.authentication.router import create_access_token

    jti = new_jti()
    payload = {
        "sub": user.email,
        "id": user.id,
        "tenant_id": user.tenant_id,
        "tv": user.token_version or 0,
        "jti": jti,
    }
    token = create_access_token(
        data=payload, expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    start(
        db,
        tenant_id=user.tenant_id,
        user_id=user.id,
        jti=jti,
        expires_at=expires_at_for(settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        user_agent=user_agent,
        ip_address=ip_address,
    )
    return token
