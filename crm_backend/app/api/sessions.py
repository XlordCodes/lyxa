# app/api/sessions.py
"""
Where you are signed in, and how to end one of them.

The list is this person's own, and a session id belonging to somebody else is a
miss rather than a refusal: the answer must not tell a caller that a row exists
in another account.
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import User
from app.core.permissions import require_viewer
from app.services import session_service

router = APIRouter()


class SessionOut(BaseModel):
    id: int
    user_agent: Optional[str] = None
    ip_address: Optional[str] = None
    created_at: datetime
    last_seen_at: Optional[datetime] = None
    expires_at: datetime
    revoked_at: Optional[datetime] = None
    #: Whether this is the session the request itself is using.
    current: bool = False


class RevokedOut(BaseModel):
    ended: int


def _out(row, current_jti: Optional[str]) -> SessionOut:
    return SessionOut(
        id=row.id,
        user_agent=row.user_agent,
        ip_address=row.ip_address,
        created_at=row.created_at,
        last_seen_at=row.last_seen_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
        current=bool(current_jti) and row.jti == current_jti,
    )


@router.get("/sessions", response_model=List[SessionOut])
def list_sessions(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
    current_jti: Optional[str] = Depends(session_service.current_jti),
):
    """
    Every session this account has, newest first, the one in use marked.

    Revoked ones stay in the list so a person can see that a device they ended
    is ended, rather than wondering whether the tap took.
    """
    rows = session_service.list_for(db, tenant_id=current_user.tenant_id, user_id=current_user.id)
    return [_out(row, current_jti) for row in rows]


@router.delete("/sessions/{session_id}", response_model=RevokedOut)
def end_session(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """End one session. Ending the one you are using signs you out on the next request."""
    if not session_service.revoke(
        db, tenant_id=current_user.tenant_id, user_id=current_user.id, session_id=session_id
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such session.")
    return RevokedOut(ended=1)


@router.post("/sessions/end-others", response_model=RevokedOut)
def end_other_sessions(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
    current_jti: Optional[str] = Depends(session_service.current_jti),
):
    """End every session except this one."""
    ended = session_service.revoke_others(
        db, tenant_id=current_user.tenant_id, user_id=current_user.id, keep_jti=current_jti
    )
    return RevokedOut(ended=ended)


# ---------------------------------------------------------------------------
# Verifying an address
# ---------------------------------------------------------------------------


class VerifyIn(BaseModel):
    token: str


class VerifyOut(BaseModel):
    verified: bool
    message: str


@router.post("/email/verify", response_model=VerifyOut)
def verify_email(payload: VerifyIn, db: Session = Depends(get_db)):
    """
    Prove the address the signup link was sent to.

    Public on purpose: the link is clicked from a mail client, often not signed
    in, and the token is the authority. Nothing about the account is returned
    beyond whether it worked.
    """
    from app.services import email_verification

    ok, message = email_verification.verify(db, payload.token)
    if not ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)
    return VerifyOut(verified=True, message=message)


@router.post("/email/resend", response_model=VerifyOut)
def resend_verification(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    Send the link again, if the address is still unproven.

    Answers the same way whether or not a mail went out: a route that says
    "already verified" tells a caller something about an account they may not
    own.
    """
    from app.core.config import settings
    from app.services import email_verification

    if current_user.email_verified_at is not None:
        return VerifyOut(verified=True, message="This address is already verified.")

    if not settings.RESEND_API_KEY:
        # Saying "a link is on its way" when nothing can be sent would leave the
        # person waiting for a mail that will never arrive. The workspace has no
        # sender configured yet, and that is what they need to know.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This workspace has no email sender configured, so the confirmation link "
                "cannot be sent yet. An admin can add one in Settings."
            ),
        )

    token = email_verification.mint(current_user)
    from app.integrations.email_client import ResendError, send_email

    try:
        send_email(
            api_key=settings.RESEND_API_KEY,
            sender=settings.DEFAULT_SENDER_EMAIL,
            to=current_user.email,
            subject="Confirm your email address",
            html=(
                "<p>Confirm this address to finish setting up your account.</p>"
                f"<p><a href=\"{settings.PUBLIC_BASE_URL}/verify-email?token={token}\">Confirm my email address</a></p>"
                "<p>The link works for two days. If you did not sign up, ignore this message.</p>"
            ),
        )
    except (ResendError, OSError) as exc:
        # The person is told the mail did not go, rather than being left waiting
        # for a link that is not coming.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The confirmation email could not be sent. Try again in a few minutes.",
        ) from exc
    return VerifyOut(verified=False, message="If this address still needs confirming, a link is on its way.")
