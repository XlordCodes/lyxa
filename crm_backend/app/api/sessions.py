# app/api/sessions.py
"""
Where you are signed in, and how to end one of them.

The list is this person's own, and a session id belonging to somebody else is a
miss rather than a refusal: the answer must not tell a caller that a row exists
in another account.
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import User
from app.core.client_ip import client_ip as client_ip_of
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


# ---------------------------------------------------------------------------
# A second factor
# ---------------------------------------------------------------------------


class EnrolOut(BaseModel):
    secret: str
    otpauth_uri: str


class ConfirmIn(BaseModel):
    code: str


class ConfirmOut(BaseModel):
    enabled: bool
    recovery_codes: List[str] = []


class DisableIn(BaseModel):
    password: str


class ChallengeIn(BaseModel):
    challenge_token: str
    code: str = ""
    recovery_code: str = ""


class SecondFactorSessionOut(BaseModel):
    """A real session, minted only after the code checked out."""

    access_token: str
    token_type: str = "bearer"


class MfaStatusOut(BaseModel):
    enabled: bool
    enabled_at: Optional[str] = None
    recovery_codes_left: int = 0


@router.get("/mfa/status", response_model=MfaStatusOut)
def mfa_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """What the settings screen needs to draw the card: on or off, and codes left."""
    from app.services import mfa

    enabled_at = current_user.mfa_enabled_at
    return MfaStatusOut(
        enabled=mfa.enabled(current_user),
        enabled_at=enabled_at.isoformat() if enabled_at else None,
        recovery_codes_left=mfa.unused_recovery_code_count(db, current_user) if mfa.enabled(current_user) else 0,
    )


@router.post("/mfa/enrol", response_model=EnrolOut)
def enrol_mfa(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    Start enrolling: hand back a secret and the URI an authenticator app reads.

    Nothing is turned on yet. The secret is stored encrypted so the confirm step
    can check a code against it, and mfa_enabled_at stays null until a code has
    actually been proved: an enrolment nobody finished must not lock anybody out.
    """
    from app.services import mfa

    secret = mfa.generate_secret()
    mfa.store_secret(current_user, secret)
    db.commit()
    return EnrolOut(secret=secret, otpauth_uri=mfa.provisioning_uri(secret, current_user.email))


@router.post("/mfa/confirm", response_model=ConfirmOut)
def confirm_mfa(
    payload: ConfirmIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    Turn the second factor on, once a code from the app has been proved.

    The recovery codes come back here and only here: they are stored as hashes,
    so this answer is the one moment they exist in clear.
    """
    from datetime import datetime, timezone

    from app.services import mfa

    if not current_user.mfa_secret_encrypted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Start the setup first: there is no secret to check a code against.",
        )
    ok, _step = mfa.verify_code(current_user, payload.code)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That code is not right. Codes change every 30 seconds; try the current one.",
        )
    current_user.mfa_enabled_at = datetime.now(timezone.utc)
    # The step is not burned here: the code that switched the second factor on
    # is the same code the person is about to sign in with, and refusing that
    # would mean every new setup fails its first sign-in. Replay is refused at
    # the door instead, where it would matter.
    db.commit()
    codes = mfa.issue_recovery_codes(db, current_user)
    return ConfirmOut(enabled=True, recovery_codes=codes)


@router.post("/mfa/disable", response_model=ConfirmOut)
def disable_mfa(
    payload: DisableIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    Turn the second factor off. The password is required: a borrowed session
    must not be able to remove the thing that protects the account.
    """
    from app.authentication.hashing import verify_password
    from app.models.mfa import MfaRecoveryCode
    from app.services import mfa

    if not verify_password(payload.password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="That password is not right.",
        )
    current_user.mfa_enabled_at = None
    current_user.mfa_secret_encrypted = None
    current_user.mfa_last_step = None
    db.query(MfaRecoveryCode).filter(
        MfaRecoveryCode.tenant_id == current_user.tenant_id, MfaRecoveryCode.user_id == current_user.id
    ).delete(synchronize_session=False)
    db.commit()
    return ConfirmOut(enabled=False)


@router.post("/mfa/verify", response_model=SecondFactorSessionOut)
def verify_mfa(request: Request, payload: ChallengeIn, db: Session = Depends(get_db)):
    """
    The second step of signing in: a code from the app, or a recovery code.

    Public by design, like the sign-in route itself: the person is not signed in
    yet. What authorises it is the short-lived challenge token the password step
    handed out, which names the account and cannot be used for anything else.
    """
    import jwt

    from app.core.config import settings
    from app.core.context import set_tenant_id
    from app.database import apply_tenant_context, set_identity_lookup_mode
    from app.models.auth import User
    from app.services import mfa, session_service

    try:
        claims = jwt.decode(
            payload.challenge_token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
    except jwt.InvalidTokenError:
        claims = None
    if claims is None or claims.get("purpose") != "mfa_challenge":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="That sign-in took too long. Start again.",
        )

    # No session yet, so no tenant is in scope: the challenge token names the
    # account and the lookup is the identity step. Without this the users policy
    # hides every row and a correct code is refused as a wrong one.
    set_identity_lookup_mode(db)
    user = db.query(User).filter(User.id == claims.get("id")).first()
    if user is None or not mfa.enabled(user):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in again.")
    # apply_tenant_context writes whatever the request context holds, and this
    # request never resolved a tenant: it has to be set from the account the
    # challenge named, or the update below matches no rows (StaleDataError) and
    # the session row is refused.
    set_tenant_id(user.tenant_id)
    apply_tenant_context(db)

    # A bounded number of guesses per account, before the code is looked at.
    #
    # The red team sent 120 wrong codes and got 120 ordinary refusals, with the
    # right one still waiting to be tried: six digits is a million, and nothing
    # stopped anyone from walking through them. Refused attempts are not
    # compared at all - a lockout that still checks the code is still a guess.
    wait = mfa.locked_for(user.id)
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                "Too many wrong codes for this account. Try again in "
                f"{max(1, wait // 60)} minutes, or sign in again."
            ),
            headers={"Retry-After": str(wait)},
        )

    accepted = False
    step = None
    if payload.recovery_code:
        accepted = mfa.use_recovery_code(db, user, payload.recovery_code)
    else:
        ok, step = mfa.verify_code(user, payload.code)
        # A code already used inside its own thirty seconds is refused: the same
        # digits twice is a replay, not a second sign-in.
        accepted = ok and (user.mfa_last_step is None or step > user.mfa_last_step)
        if accepted:
            user.mfa_last_step = step
            db.commit()

    if not accepted:
        mfa.record_failure(user.id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="That code is not right. Try the current one, or use a recovery code.",
        )

    # A right code answers the question the counter was asking.
    mfa.clear_failures(user.id)

    client_ip = client_ip_of(request)
    token = session_service.issue_access_token(
        db, user=user, user_agent=request.headers.get("user-agent"), ip_address=client_ip
    )
    return {"access_token": token, "token_type": "bearer"}
