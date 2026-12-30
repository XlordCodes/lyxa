"""
Signing in, and the account routes that go with it: registration, invites, sessions and the profile.

The sign-in path is the guarded part. It counts failures per account and per
network address, asks for a second factor when the account has one, refuses an
address that was never proved, and only then mints a token that names the session
row it opened, so the session can be ended from the settings screen.
"""

from typing import Optional
# app/authentication/router.py
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Request, status, Header
from fastapi.security import OAuth2PasswordRequestForm
import jwt
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app import database
from app import models
from app.models.tenant import Tenant
from app.core.client_ip import client_ip as client_ip_of
from app.core.config import settings
from app.core.context import set_tenant_id
from app.core.reauth import CONFIRM_HEADER, require_password
from app.core.roles import ROLE_ADMIN
import logging

logger = logging.getLogger(__name__)
from . import crud, hashing, schemas

# The auth dependencies live in app.authentication.deps so that
# app.core.permissions can use them without a circular import. They are
# re-exported here because the other routers import them from this module.
from app.authentication.deps import RoleChecker, get_current_user  # noqa: F401
from app.core.permissions import require_admin, require_viewer
from app.services import captcha
from app.services import legal
from app.services.audit_service import AuditService

# --- CONFIGURATION ---

router = APIRouter(
    tags=["Authentication"]
)

# --- RATE LIMITING ---

# Per account: five wrong passwords in five minutes.
MAX_ATTEMPTS = 5
# Per network: a much higher ceiling, because a whole office shares one address.
# This is what throttles spraying across many accounts, which a per-account
# counter cannot see.
MAX_IP_ATTEMPTS = 20
LOCKOUT_TIME = 300  # 5 minutes in seconds

# The counters are in process memory, so they are bounded on purpose: without a
# cap, an unauthenticated caller grows this map by one key per username it
# tries. Oldest entries go first; the per-network ceiling above is what stops a
# flood of usernames from evicting a real account's counter.
MAX_TRACKED_KEYS = 10_000

# (kind, value) -> timestamps of recent failures, oldest first.
_failed_login_attempts: "OrderedDict[tuple[str, str], list[float]]" = OrderedDict()

#: A bcrypt hash nobody's password will match, verified when the address is not
#: one this product knows. It exists so an unknown address costs the same as a
#: wrong password: the difference in time was the enumeration oracle.
_NO_SUCH_ACCOUNT_HASH = hashing.hash_password("no-account-this-is-only-for-timing")


def _recent_failures(key: tuple[str, str], now: float) -> list[float]:
    """Failures inside the lockout window, and forget the key when there are none."""
    stamps = [ts for ts in _failed_login_attempts.get(key, ()) if now - ts < LOCKOUT_TIME]
    if stamps:
        _failed_login_attempts[key] = stamps
        _failed_login_attempts.move_to_end(key)
    else:
        _failed_login_attempts.pop(key, None)
    return stamps


def _record_failure(key: tuple[str, str], now: float) -> None:
    _recent_failures(key, now)
    _failed_login_attempts.setdefault(key, []).append(now)
    _failed_login_attempts.move_to_end(key)
    while len(_failed_login_attempts) > MAX_TRACKED_KEYS:
        _failed_login_attempts.popitem(last=False)


def _clear_failures(key: tuple[str, str]) -> None:
    _failed_login_attempts.pop(key, None)

# --- HELPER FUNCTIONS ---

def create_access_token(data: dict, expires_delta: timedelta | None = None):
    """Creates a new JWT access token using centralized settings."""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return encoded_jwt

@router.put("/users/me", response_model=schemas.User)
async def update_user_profile(
    user_update: schemas.UserUpdate,
    current_user: models.User = Depends(require_viewer()),
    db: Session = Depends(database.get_db)
):
    """
    Update current user's profile information.
    """
    # An address change is not a profile edit: it is the channel a password
    # reset and every invoice go to, so it is checked, stored unproven, and the
    # confirmation link goes to the new address. The old address stops working
    # the moment this commits, because sign-in looks up the address on the row.
    if user_update.email is not None:
        wanted = crud.normalise_email(user_update.email)
        if not wanted or "@" not in wanted:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="That does not look like an email address.",
            )
        if wanted != (current_user.email or "").lower():
            taken = crud.get_user_by_email(db, wanted)
            if taken is not None and taken.id != current_user.id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="That address is already on another account.",
                )
            current_user.email = wanted
            # A new address is unproven until somebody opens the link. Until
            # then the account keeps the grace period a new signup has, and the
            # confirmation screen can send the link again.
            current_user.email_verified_at = None
            db.commit()
            db.refresh(current_user)

    updated_user = crud.update_user_profile(
        db=db,
        user_id=current_user.id,
        user_update=user_update
    )
    
    # Ensure role is loaded for serialization
    db.refresh(updated_user, ['role'])
    if updated_user and updated_user.role:
        setattr(updated_user, 'role_name', updated_user.role.name)
    
    return updated_user


@router.put("/users/password", status_code=status.HTTP_204_NO_CONTENT)
async def update_user_password(
    password_update: schemas.PasswordUpdate,
    current_user: models.User = Depends(require_viewer()),
    db: Session = Depends(database.get_db)
):
    """
    Update current user's password. Requires current password verification.
    """
    crud.update_user_password(
        db=db,
        user_id=current_user.id,
        password_update=password_update
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    current_user: models.User = Depends(require_viewer()),
    db: Session = Depends(database.get_db),
):
    """
    End the session the caller is holding, and every other session on the
    account.

    A bearer token cannot be deleted - the server keeps no session for it - so
    the way to end one is to make it stale. The token carries the version it was
    minted at, and every request compares it with the user's current version, so
    bumping that version ends this token and every other one minted before now.

    That is the same mechanism password change, password reset, a role change
    and a removal already use, which is why this route is short: the interesting
    part was deciding that logging out should mean "end the sessions", not "ask
    the browser to forget".

    Bumping the whole account rather than one device is deliberate. Somebody who
    logs out is usually ending a session they are unsure about, and leaving a
    copy alive on another device is the case they are trying to close.
    """
    current_user.token_version = (current_user.token_version or 0) + 1
    db.commit()


@router.get("/roles", response_model=list[schemas.RoleSchema])
async def get_roles(
    current_user: models.User = Depends(require_admin()),
    db: Session = Depends(database.get_db)
):
    """
    Get list of available roles for user invitation.
    Includes both global and tenant-specific roles.
    """
    return crud.get_roles(db, current_user.tenant_id)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tenant_user(
    user_id: int,
    confirm_password: Optional[str] = Header(None, alias=CONFIRM_HEADER),
    current_user: models.User = Depends(require_admin()),
    db: Session = Depends(database.get_db)
):
    """
    Delete a user from the current tenant workspace.
    Admin only. Cannot delete self.
    Strictly filtered by tenant_id to prevent cross-workspace deletion.
    """
    # Removing a teammate takes their history with them, so the caller proves it
    # is them rather than relying on the token alone.
    require_password(current_user, confirm_password)

    # Prevent admin from deleting themselves
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot delete your own account"
        )
    
    # Verify user belongs to current tenant
    user = db.query(models.User)\
        .filter(models.User.id == user_id)\
        .filter(models.User.tenant_id == current_user.tenant_id)\
        .first()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found in this workspace"
        )
    
    # Deleting the only admin has the same effect as demoting them: nobody can
    # invite, change a role or open the settings again. The self-delete guard
    # above covers the common case; this covers the rest of them.
    if user.role is not None and user.role.name == ROLE_ADMIN:
        admins = (
            db.query(models.User)
            .join(models.Role, models.Role.id == models.User.role_id)
            .filter(
                models.User.tenant_id == current_user.tenant_id,
                models.Role.name == ROLE_ADMIN,
            )
            .count()
        )
        if admins <= 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This is the only admin in the workspace. Make someone else an "
                "admin before removing them.",
            )

    # The audit trail keeps its history. What the member did stays on the row,
    # the actor is nulled by the foreign key, and the email is copied across
    # first because it is the only thing left that says who acted. A trail that
    # loses its history the moment somebody leaves is not a trail.
    db.query(models.AuditLog).filter(models.AuditLog.actor_id == user.id).update(
        {models.AuditLog.actor_email: user.email}, synchronize_session=False
    )

    # Everything that belongs to the business - contacts, tasks, leads, deals,
    # quotes, files, the audit trail - survives with its owner nulled. Only the
    # person's own rows (sessions, resets, notifications, recovery codes, legal
    # acceptances) go with them, which is what those foreign keys say.
    db.delete(user)
    db.commit()


@router.get("/tenant/users", response_model=list[schemas.User])
async def get_tenant_users(
    current_user: models.User = Depends(require_admin()),
    db: Session = Depends(database.get_db)
):
    """
    Get all users in the current tenant workspace.
    Strictly filtered by tenant_id to prevent cross-workspace access.
    """
    users = crud.get_tenant_users(db, current_user.tenant_id)
    
    # Inject role_name for serialization
    for user in users:
        if user and user.role:
            setattr(user, 'role_name', user.role.name)
    
    return users


def _role_in_workspace(db: Session, role_id: int, tenant_id: int):
    """
    The role this invite names, if this workspace may use it.

    A role is a workspace-scoped grant, so an id from another workspace is not
    assignable here even though the row exists - and "Role not found in this
    workspace" told the person nothing about which ids would have worked, which
    is the dead end an admin reported. The refusal names the roles this workspace
    can invite somebody as, so the next attempt can be right.
    """
    available = [
        role.name
        for role in db.query(models.Role)
        .filter(models.Role.tenant_id.in_([tenant_id]))
        .order_by(models.Role.id)
        .all()
    ]
    choices = ", ".join(available) if available else "admin, member or viewer"

    role = db.query(models.Role).filter(models.Role.id == role_id).first()
    if role is None:
        # Under RLS a role from another workspace is invisible here, so "no such
        # role" and "not yours" arrive the same way. Answer the question the
        # caller actually asked - is this id usable here - rather than claiming
        # an id does not exist when it may exist somewhere else.
        raise HTTPException(
            status_code=400,
            detail=(
                f"That role is not available in this workspace. This workspace can "
                f"invite somebody as {choices}."
            ),
        )
    if role.tenant_id not in (None, tenant_id):
        raise HTTPException(
            status_code=400,
            detail=(
                f"That role is not available in this workspace. This workspace can "
                f"invite somebody as {choices}."
            ),
        )
    return role


def _send_invite(db: Session, invite_row, token: str, tenant_id: int, invited_by: str) -> None:
    """Mail one invitation. A failure is raised, so the caller can fall back."""
    from app.core.config import settings as app_settings
    from app.services.email_service import Emailer

    link = f"{app_settings.PUBLIC_BASE_URL.rstrip('/')}/accept-invite?token={token}"
    Emailer().send_mail(
        db=db,
        tenant_id=tenant_id,
        to_email=invite_row.email,
        subject=f"{invited_by} invited you to their Lyxa workspace",
        template_name="invite",
        context={
            "invited_by": invited_by,
            "accept_url": link,
            "ttl_hours": app_settings.INVITE_TTL_HOURS,
        },
    )


@router.post("/users/invite", response_model=schemas.UserInviteResponse, status_code=status.HTTP_201_CREATED)
async def invite_user(
    invite_data: schemas.UserInvite,
    current_user: models.User = Depends(require_admin()),
    db: Session = Depends(database.get_db)
):
    """
    Invite somebody into this workspace.

    Two paths, chosen by whether this workspace can send email at all:

    - **It can:** an invitation row is written and a link is emailed. The person
      sets their own name and password, and no password ever travels through a
      chat. Nothing appears in the team list until they accept.
    - **It cannot:** the old path runs - the account is created now with a
      temporary password that comes back in this response for the admin to pass
      on however they can. That password does not expire, which is why the
      response says ``emailed: false`` so the caller knows which shape it got.

    The fallback exists because the alternative is a workspace with no email key
    that cannot invite anybody at all.
    """
    from app.services import invite as invite_service
    from app.services import plans
    from app.services.channel_credentials import resend_api_key
    from app.services.email_service import EmailSuppressed

    _role_in_workspace(db, invite_data.role_id, current_user.tenant_id)

    # A seat is a promise the workspace has already made, so the check happens
    # before any invitation row or email exists: an invitation that cannot be
    # accepted is worse than a refusal, because the person on the other end has
    # already been told to join.
    tenant = db.query(models.Tenant).filter(models.Tenant.id == current_user.tenant_id).first()
    try:
        plans.check_seat_available(db, tenant)
    except plans.SeatLimitReached as limit:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(limit))

    # One address belongs to one account, and the account table is keyed by it
    # globally. Without this check the fallback path lets the unique index
    # answer 500, and the email path mints a link that the accept route then
    # refuses: the admin is told the invitation went out and the person can
    # never use it. The lookup is cross-tenant by nature, so it declares that
    # and hands the session back to this workspace's tenant before anything is
    # written.
    from app.database import apply_tenant_context, set_identity_lookup_mode

    set_identity_lookup_mode(db)
    existing = (
        db.query(models.User)
        .filter(func.lower(models.User.email) == str(invite_data.email).lower())
        .first()
    )
    apply_tenant_context(db)
    if existing is not None:
        if existing.tenant_id == current_user.tenant_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="That person is already a member of this workspace.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "That address already has an account in another workspace. One address "
                "belongs to one workspace, so invite them with a different address."
            ),
        )

    can_email = bool(resend_api_key(db, current_user.tenant_id))
    if can_email:
        token, row = invite_service.mint(
            db,
            tenant_id=current_user.tenant_id,
            email=str(invite_data.email),
            role_id=invite_data.role_id,
            created_by=current_user.id,
        )
        try:
            _send_invite(db, row, token, current_user.tenant_id, current_user.name or current_user.email)
            return {
                "invited": True,
                "emailed": True,
                "invite_id": row.id,
                "expires_at": row.expires_at,
            }
        except (EmailSuppressed, Exception) as exc:  # noqa: BLE001
            # The email did not go. Fall through to the temporary password: an
            # invitation nobody received is not an invitation, and the admin is
            # standing there waiting to hand something over.
            logger.warning(
                "invite email failed (%s); falling back to a temporary password",
                type(exc).__name__,
            )
            db.delete(row)
            db.commit()

    user, temporary_password = crud.invite_user(db, current_user.tenant_id, invite_data)

    if user and user.role:
        setattr(user, 'role_name', user.role.name)

    return {
        "user": user,
        "temporary_password": temporary_password,
        "emailed": False,
    }


@router.get("/users/invites", response_model=list[schemas.OpenInvite])
def open_invites(
    current_user: models.User = Depends(require_admin()),
    db: Session = Depends(database.get_db),
):
    """
    The invitations nobody has accepted yet, for this workspace.

    A resend needs an invite id, and without this there was no way to get one
    from inside the product: an admin whose invitation was lost or filtered
    could see the seat was taken and could do nothing about it. Expired rows are
    left out - a link that has already died is not something to resend, it is
    something to replace - and used rows are left out because those are people.
    """
    from app.models.invite import Invite

    now = datetime.now(timezone.utc)
    rows = (
        db.query(Invite)
        .filter(
            Invite.tenant_id == current_user.tenant_id,
            Invite.used_at.is_(None),
            Invite.expires_at > now,
        )
        .order_by(Invite.created_at.desc())
        .all()
    )
    roles = {role.id: role.name for role in db.query(models.Role).all()}
    return [
        schemas.OpenInvite(
            id=row.id,
            email=row.email,
            role_name=roles.get(row.role_id),
            expires_at=row.expires_at,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post(
    "/users/invite/{invite_id}/resend",
    response_model=schemas.UserInviteResponse,
    status_code=status.HTTP_200_OK,
)
async def resend_invite(
    invite_id: int,
    current_user: models.User = Depends(require_admin()),
    db: Session = Depends(database.get_db),
):
    """
    Send a fresh link for an invitation that has not been accepted.

    A resend mints a new token and retires the old one, so a link that was
    forwarded, or sat in a mailbox somebody else can read, stops working.
    """
    from app.models.invite import Invite
    from app.services import invite as invite_service

    row = (
        db.query(Invite)
        .filter(Invite.id == invite_id, Invite.tenant_id == current_user.tenant_id)
        .first()
    )
    if row is None or row.used_at is not None:
        raise HTTPException(status_code=404, detail="That invitation is no longer open.")

    token, fresh = invite_service.mint(
        db,
        tenant_id=current_user.tenant_id,
        email=row.email,
        role_id=row.role_id,
        created_by=current_user.id,
    )
    _send_invite(db, fresh, token, current_user.tenant_id, current_user.name or current_user.email)

    return {
        "invited": True,
        "emailed": True,
        "invite_id": fresh.id,
        "expires_at": fresh.expires_at,
    }

class InviteRevoked(BaseModel):
    """What withdrawing an invitation answers."""

    revoked: bool
    invite_id: int


@router.delete("/users/invites/{invite_id}", response_model=InviteRevoked)
def revoke_invite(
    invite_id: int,
    current_user: models.User = Depends(require_admin()),
    db: Session = Depends(database.get_db),
):
    """
    Withdraw an invitation nobody has accepted.

    The card says "Manage workspace users and invitations", and until this route
    existed the only thing an admin could do with a link they had mis-sent was
    resend it - which mints another one. An invitation that has been accepted is
    a user, and the thing to do with a user is remove them; this is only for the
    link that is still waiting.

    The token stops working the moment this returns: the accept path looks only
    at invitations that are still open, and this closes this one.
    """
    from app.models.invite import Invite
    from app.services.audit_service import AuditService
    from datetime import datetime, timezone

    row = (
        db.query(Invite)
        .filter(Invite.id == invite_id, Invite.tenant_id == current_user.tenant_id)
        .first()
    )
    if row is None or row.used_at is not None:
        raise HTTPException(
            status_code=404,
            detail="That invitation is no longer open, so there is nothing to withdraw.",
        )

    row.used_at = datetime.now(timezone.utc)
    AuditService(db).log_event(
        actor_id=current_user.id,
        entity="Invite",
        entity_id=row.id,
        action="revoke",
        changes={"email": {"old": row.email, "new": None}},
        tenant_id=current_user.tenant_id,
    )
    db.commit()

    return {"revoked": True, "invite_id": row.id}


# --- API ENDPOINTS ---

@router.get("/captcha", response_model=schemas.CaptchaOut)
def signup_captcha(db: Session = Depends(database.get_db)):
    """
    A question to answer before a workspace is created.

    Signup needs no session and makes a workspace from nothing, so it is the one
    route a script can call a thousand times an hour; this is what it has to get
    past. The answer stays on the server, and the challenge it belongs to is good
    for one attempt.
    """
    challenge = captcha.issue(db)
    return schemas.CaptchaOut(
        id=challenge.id, question=challenge.question, expires_in=challenge.expires_in
    )


@router.post("/register", response_model=schemas.User, status_code=status.HTTP_201_CREATED)
def register_user(request: Request, user: schemas.UserCreate, db: Session = Depends(database.get_db)):
    """
    Registers a new user and provisions a SaaS workspace.
    
    Atomic operations:
    1. Creates a new Tenant (workspace)
    2. Creates the User and binds them to the tenant
    3. Assigns 'admin' role for the new workspace
    
    If any step fails, the entire transaction is rolled back.
    """
    # The challenge is answered first, before the legal check and before any row
    # is written: a signup that fails it must leave nothing behind, and a script
    # should not be able to make the database do work for it.
    if not captcha.verify(db, user.captcha_id, user.captcha_answer):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That answer was not right, or the question has expired. Ask for a new one.",
        )

    # The acceptance is checked before anything is created: a signup that does
    # not carry the current versions is refused, not recorded with a hole in it.
    accepted = {
        "terms": user.accepted_terms_version or "",
        "privacy": user.accepted_privacy_version or "",
    }
    try:
        legal.check_versions(accepted)
    except legal.AcceptanceRefused as refused:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(refused)
        )

    hashed_password = hashing.hash_password(user.password)
    # Signup creates the workspace row itself and checks the email across every
    # workspace, so neither step can run under a tenant: the tenants insert has
    # no tenant to write into and the WITH CHECK rejects it, and the duplicate
    # check would be blind. Declared here, then the new workspace's own rows are
    # written under its tenant.
    database.set_identity_lookup_mode(db)
    new_user = crud.register_workspace(
        db=db,
        email=user.email,
        name=user.name,
        hashed_password=hashed_password,
        company_name=getattr(user, 'company_name', None),
        currency=getattr(user, 'currency', None),
    )
    set_tenant_id(new_user.tenant_id)
    database.apply_tenant_context(db)

    # The receipt, in the same transaction as the account: a workspace that
    # exists without one is the state this work removes.
    rows = legal.record(
        db,
        tenant_id=new_user.tenant_id,
        user_id=new_user.id,
        accepted=accepted,
        ip_address=client_ip_of(request),
        user_agent=request.headers.get("user-agent") if request else None,
    )
    AuditService(db).log_event(
        actor_id=new_user.id,
        entity="user",
        entity_id=new_user.id,
        action="legal_acceptance",
        changes={row.document: {"after": row.version} for row in rows},
        meta={"published": rows[0].published if rows else False},
        tenant_id=new_user.tenant_id,
    )
    db.commit()
    # Re-fetch with eager-loaded role so Pydantic's @computed_field role_name resolves
    new_user = crud.get_user_by_email(db, email=user.email)
    # The same decoration /auth/users/me applies: the response says which money
    # the workspace keeps, so a client that reads it does not decide the
    # workspace has no currency and fall back to dollars on the first screen.
    return _decorate_user(db, new_user)


@router.post("/token", response_model=schemas.Token)
def login_for_access_token(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(database.get_db)
):
    """Check the password, then refuse, ask for a second factor, or return a token that names the session it opened."""
    # --- Rate Limiting ---
    #
    # Counted two ways: per account, and per network. The account counter alone
    # was the only thing standing between an attacker and a known account, and
    # it had two problems: it let anyone lock a real user out by guessing wrong
    # five times, and it never noticed one caller working through a list of
    # different accounts.
    #
    # The client address is the socket peer. A deployment behind a proxy needs
    # the proxy to be trusted explicitly before X-Forwarded-For is believed;
    # taking it on faith here would let anyone claim any address.
    username = form_data.username
    now = time.time()
    #: Resolved once, by the server, through app/core/client_ip.py - a header read
    #: here would be a header anyone could send.
    client_ip = client_ip_of(request)
    user_key = ("user", username.strip().lower())
    ip_key = ("ip", client_ip)

    # The account lookup has to read across workspaces: at sign-in nobody knows
    # which one yet, and `users` is policed like every other tenant-scoped
    # table, so on a plain session the policy matches no rows and a correct
    # password comes back as a wrong one. Declared for this query only; the
    # workspace it finds is applied straight after, so everything below runs
    # confined to it.
    database.set_identity_lookup_mode(db)
    user = crud.get_user_by_email(db, email=username)
    if user is not None:
        set_tenant_id(user.tenant_id)
        database.apply_tenant_context(db)
    else:
        # bcrypt runs for an address that is not here too. Without this the
        # answer time said whether the account exists - roughly 300ms for a
        # real address and 88ms for an unknown one - which is the whole of what
        # an enumeration needs, from a request nobody needs an account to make.
        hashing.verify_password(form_data.password, _NO_SUCH_ACCOUNT_HASH)
    password_ok = bool(user) and hashing.verify_password(form_data.password, user.hashed_password)

    if not password_ok:
        # A refused sign-in is an event somebody may need to look at later: a
        # spray, a leaked password being tried, an employee who has left. It is
        # logged with the account name and the network, never the password, and
        # never whether the account exists.
        logger.warning(
            "failed sign-in",
            extra={
                "account": user_key[1],
                "client_ip": client_ip,
                "account_locked": len(_recent_failures(user_key, now)) >= MAX_ATTEMPTS,
            },
        )
        # A correct password is never refused: the account counter slows wrong
        # guesses down, and must not become a way to keep someone out of their
        # own account. The same rule now holds for the network counter, which
        # used to run BEFORE the password was checked - so one attacker behind a
        # proxy refused sign-in for every workspace sharing that address, which
        # is the whole-product outage the red team proved. The network bucket is
        # read here instead, on a wrong password, where it can only refuse the
        # caller who is already failing.
        if len(_recent_failures(ip_key, now)) >= MAX_IP_ATTEMPTS:
            _record_failure(ip_key, now)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many sign-in attempts from this network. Try again in a few minutes.",
                headers={"Retry-After": str(LOCKOUT_TIME)},
            )
        if len(_recent_failures(user_key, now)) >= MAX_ATTEMPTS:
            _record_failure(ip_key, now)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed attempts for this account. Try again in a few minutes.",
                headers={"Retry-After": str(LOCKOUT_TIME)},
            )
        _record_failure(user_key, now)
        _record_failure(ip_key, now)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # A successful sign-in clears this account's failures and nothing else.
    #
    # It used to clear the network's bucket as well, which gave anyone holding
    # one valid account an unlimited spray: nineteen wrong guesses, one right
    # sign-in to wipe the network counter, nineteen more. The bucket is for
    # guesses, and a correct password for one account says nothing about the
    # other addresses that address is trying. It now empties only as the window
    # passes.
    _clear_failures(user_key)

    # An account that never proved its address has a week from creation, and
    # then it has to: an unproven address is where a password reset goes.
    from app.services import email_verification

    # A closed workspace is refused at the door, not after the password. The
    # console is where it gets reopened, so the console's own resolver skips this
    # check - see app/authentication/deps.py - but sign-in does not.
    suspended_at = (
        db.query(models.Tenant.suspended_at)
        .filter(models.Tenant.id == user.tenant_id)
        .scalar()
    )
    if suspended_at is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This workspace is suspended. Ask the people who run the platform to reopen it.",
        )

    refusal = email_verification.sign_in_refused(user)
    if refusal:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=refusal)

    # A second factor, when this account has one. The password is right, so the
    # answer is not a refusal: it is a short-lived challenge that says which
    # account may finish signing in, and cannot be used for anything else.
    from app.services import mfa as mfa_service

    if mfa_service.enabled(user):
        challenge = jwt.encode(
            {
                "sub": user.email,
                "id": user.id,
                "purpose": "mfa_challenge",
                "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
            },
            settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
        )
        return {"mfa_required": True, "challenge_token": challenge, "token_type": "bearer"}

    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    
    # This allows the middleware to extract them later for RLS context
    token_payload = {
        "sub": user.email,
        "id": user.id,
        "tenant_id": user.tenant_id,
        # The version this token belongs to. A bump on the user row makes every
        # token minted before it stale, which is how a removal, a demotion or a
        # password change ends a session that is already open.
        "tv": user.token_version or 0,
    }
    
    # The session row is what makes this token endable from the settings screen.
    # The jti names it, and the row carries the device and the expiry.
    from app.services import session_service

    jti = session_service.new_jti()
    token_payload["jti"] = jti
    access_token = create_access_token(
        data=token_payload, expires_delta=access_token_expires
    )
    session_service.start(
        db,
        tenant_id=user.tenant_id,
        user_id=user.id,
        jti=jti,
        expires_at=session_service.expires_at_for(settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        user_agent=request.headers.get("user-agent"),
        ip_address=client_ip,
    )
    return {"access_token": access_token, "token_type": "bearer"}


@router.get("/users/me", response_model=schemas.User)
async def read_users_me(
    current_user: models.User = Depends(require_viewer()),
    db: Session = Depends(database.get_db)
):
    """
    A protected route to fetch the current authenticated user's details.
    
    Bypasses broken Pydantic computed field serialization by explicitly
    fetching role data and constructing a guaranteed valid response.
    This eliminates ORM detachment and lazy loading race conditions.
    """
    # EXPLICIT JOINED LOAD - bypasses all detached relationship issues
    user = db.query(models.User)\
        .options(joinedload(models.User.role))\
        .filter(models.User.id == current_user.id)\
        .first()
    return _decorate_user(db, user)


def _decorate_user(db: Session, user: Optional[models.User]) -> Optional[models.User]:
    """
    The fields the user schema reports that are not columns on the user row.

    Signup returns a user too, and it used to skip this: the response said the
    workspace currency was null while the workspace was on INR, so a client that
    reads the field decided there was no currency and fell back to dollars on
    the first screen. One function, both routes.
    """
    if user is None:
        return None

    # MATHEMATICAL GUARANTEE: role_name will never be null for valid users
    # Force serialize role name directly before Pydantic sees it
    if user.role:
        # Inject role_name directly onto the instance before serialization
        setattr(user, 'role_name', user.role.name)

    # Whether the address is proven, for the banner in the shell.
    setattr(user, 'email_verified', user.email_verified_at is not None)

    # The workspace currency travels with the profile because every signed-in
    # role needs it to format money, and /tenants/{id} is admin-only.
    if user.tenant_id:
        tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
        if tenant:
            setattr(user, 'workspace_currency', tenant.currency)

    return user
