# app/api/password_reset.py
"""
The two public routes that let somebody back into their own account.

Both are unauthenticated by nature, so both are written as if the caller is
hostile: rate limited per network and per account, answering the same thing
whether or not the account exists, and never repeating what went wrong.

The request route does its work in this order, and the order matters: count the
attempt first, then look the account up, then send the mail. A failure to send
is logged and swallowed, because telling the caller "we could not email you"
tells them the address was real.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy.orm import Session

from app.authentication import crud, schemas
from app.core.config import settings
from app.core.context import get_request_id, set_tenant_id
from app.database import apply_tenant_context, get_db, set_identity_lookup_mode
from app.services import password_reset, public_rate_limit
from app.services.audit_service import AuditService
from app.services.email_service import Emailer, EmailSuppressed

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Authentication"])


class ResetRequest(BaseModel):
    email: EmailStr


class ResetAck(BaseModel):
    """The one answer the request route ever gives, whatever happened behind it."""

    message: str


class ResetConfirm(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    new_password: str = Field(..., min_length=8)

    @field_validator("new_password")
    @classmethod
    def _complexity(cls, value: str) -> str:
        """The same rule the register and change-password forms apply."""
        return schemas.PasswordUpdate.validate_password_complexity(value)


@router.post(
    "/password-reset/request",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ResetAck,
)
async def request_password_reset(
    payload: ResetRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Send a reset link, if that address belongs to an account.

    The answer is identical in every case - known address, unknown address,
    email provider down - because the difference is exactly what an attacker
    wants to learn from this form.
    """
    client_ip = request.client.host if request.client else "unknown"
    await public_rate_limit.check("ip", client_ip)
    await public_rate_limit.check("email", payload.email)

    # The email is globally unique and the tenant is what this lookup is trying
    # to find, so the identity query reads across tenants - the same posture as
    # the login route, and only for this one query.
    set_identity_lookup_mode(db)
    user = crud.get_user_by_email(db, email=str(payload.email))

    if user is not None and user.tenant_id is not None:
        # The workspace the lookup found, applied before anything is written.
        # apply_tenant_context writes whatever the request context holds, and
        # this route has no token to have put a tenant there, so the value has
        # to be set first: without it the reset row is inserted under no tenant
        # and the policy rejects it.
        set_tenant_id(user.tenant_id)
        apply_tenant_context(db)
        try:
            token, _row = password_reset.mint(db, user, requested_ip=client_ip)
            link = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/reset-password?token={token}"
            Emailer().send_mail(
                db=db,
                tenant_id=user.tenant_id,
                to_email=user.email,
                subject="Set a new password for your Northstar account",
                template_name="password_reset",
                context={
                    "name": user.name,
                    "reset_url": link,
                    "ttl_minutes": password_reset.ttl_minutes(),
                },
            )
            logger.info(
                "password reset requested",
                extra={"user_id": user.id, "request_id": get_request_id()},
            )
        except EmailSuppressed:
            # No email key for this workspace. The caller is told the same thing
            # as always; the admin still has the old path of setting a password.
            logger.warning(
                "password reset requested but this workspace cannot send email",
                extra={"user_id": user.id, "request_id": get_request_id()},
            )
        except Exception as exc:  # noqa: BLE001 - the answer must not vary
            logger.error(
                "password reset email failed: %s",
                type(exc).__name__,
                extra={"user_id": user.id, "request_id": get_request_id()},
            )

    return {"message": password_reset.SAME_ANSWER}


@router.post("/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT)
async def confirm_password_reset(
    payload: ResetConfirm,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Use a reset link once: set the password and end every open session.

    Unknown, expired and already-used tokens all answer the same way, so the
    endpoint cannot be used to test whether a token was ever real.
    """
    client_ip = request.client.host if request.client else "unknown"
    await public_rate_limit.check("ip", client_ip)
    # A tighter counter on this route alone: it is the one public form where a
    # wrong answer is a guess at a secret rather than a request for mail.
    await public_rate_limit.check_attempt("reset-token", client_ip)

    # The token names a row, and the row is tenant-scoped. Finding it is the same
    # cross-tenant lookup the login route does, keyed by a 256-bit secret.
    set_identity_lookup_mode(db)
    try:
        user = password_reset.consume(db, payload.token, payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    await public_rate_limit.clear("reset-token", client_ip)
    AuditService(db).log_event(
        actor_id=user.id,
        entity="User",
        entity_id=user.id,
        action="update",
        changes={"password": {"old": "set", "new": "reset through an emailed link"}},
        tenant_id=user.tenant_id,
    )
    db.commit()


class InviteAccepted(BaseModel):
    """What the invitee gets back: their address, and nothing else."""

    email: EmailStr


class InviteAccept(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=8)

    @field_validator("password")
    @classmethod
    def _complexity(cls, value: str) -> str:
        return schemas.PasswordUpdate.validate_password_complexity(value)


@router.post(
    "/invite/accept",
    status_code=status.HTTP_201_CREATED,
    response_model=InviteAccepted,
)
async def accept_invite(
    payload: InviteAccept,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Turn an invitation into an account, once.

    Public by nature: the person has no session yet. The token in the body is
    the only thing that authorises this, it is single use, and it expires.
    """
    from app.services import invite as invite_service

    client_ip = request.client.host if request.client else "unknown"
    await public_rate_limit.check("ip", client_ip)

    # The invite names a workspace this caller cannot claim to be in yet, so the
    # lookup reads across tenants - the same posture as login, keyed by a
    # 256-bit secret.
    set_identity_lookup_mode(db)
    try:
        user = invite_service.accept(
            db, payload.token, name=payload.name, password=payload.password
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    AuditService(db).log_event(
        actor_id=user.id,
        entity="User",
        entity_id=user.id,
        action="create",
        changes={"invitation": {"old": "sent", "new": "accepted"}},
        tenant_id=user.tenant_id,
    )
    db.commit()

    return {"email": user.email}
