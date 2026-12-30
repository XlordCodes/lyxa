# app/authentication/deps.py
"""
Module: Authentication Dependencies
Context: Core Identity

The single home for the shared FastAPI auth dependencies:

- oauth2_scheme: extracts the bearer token from the Authorization header
- get_current_user: resolves the caller from the token
- RoleChecker: role-based access control; returns the authenticated user

app.authentication.router and app.core.permissions both import from this module,
so there is exactly one implementation of each dependency and no circular import
between them.
"""

from typing import List, Union

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
import jwt
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app import database, models
from app.core.config import settings
from app.core.context import set_tenant_id, set_user_id

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/v1/api/auth/token")


async def _resolve_session_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(database.get_db),
) -> models.User:
    """
    Resolve the authenticated user from the bearer token.

    The user is loaded in a worker thread so the event loop is not blocked, and
    the role is eager-loaded by crud.get_user_by_email, so response models that
    read role_name do not trigger a second query.
    """
    from app.authentication import crud, schemas

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        # A token minted for one job is not a session. Verification links and
        # second-factor challenges are handed to whoever holds the link or the
        # password, so accepting them here would hand out the account itself.
        if payload.get("purpose"):
            raise credentials_exception
        email: str = payload.get("sub")
        if email is None:
            raise credentials_exception
        token_data = schemas.TokenData(email=email)
    except jwt.InvalidTokenError:
        raise credentials_exception

    # The token names a user, not a workspace, and the users table is filtered
    # by tenant, so this one query has to read across tenants to find the caller
    # at all. It runs before anything else in the request.
    await run_in_threadpool(database.set_identity_lookup_mode, db)

    user = await run_in_threadpool(crud.get_user_by_email, db, email=token_data.email)
    if user is None:
        raise credentials_exception

    # A token minted before the user's version was bumped is stale, whatever its
    # expiry says: the account's authority changed, so the session that was
    # issued under the old authority ends here.
    if int(payload.get("tv", 0)) != int(user.token_version or 0):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session has ended. Sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # A token that names a session has to find it still open. Tokens minted
    # before sessions existed carry no jti and are left to expire.
    jti = payload.get("jti")
    if jti is not None:
        from app.services import session_service

        if not await run_in_threadpool(session_service.active, db, jti):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="This session has been signed out. Sign in again.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        await run_in_threadpool(session_service.touch, db, jti)

    if user.tenant_id is None:
        # Every account belongs to a workspace. Without one there is no tenant
        # to scope the request to, and running unscoped is how a row leaks.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is not attached to a workspace.",
        )

    # Set the context variables on the main event loop so audit logs and the RLS
    # session hook see the caller. The tenant comes from the stored user rather
    # than the token payload, so a stale token cannot claim another workspace.
    set_user_id(user.id)
    set_tenant_id(user.tenant_id)

    # The transaction began before we knew the tenant, so write it into the
    # transaction that is already open. Without this the rest of the request
    # would run under whatever the middleware read from the token, and a token
    # without a tenant claim would run with no tenant at all.
    await run_in_threadpool(database.apply_tenant_context, db)

    return user


def _suspended_at(db: Session, tenant_id: int):
    """When the caller's workspace was closed, or None while it is open."""
    return (
        db.query(models.Tenant.suspended_at)
        .filter(models.Tenant.id == tenant_id)
        .scalar()
    )


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(database.get_db),
) -> models.User:
    """
    The caller of an ordinary route: a real session in a workspace that is open.

    A suspended workspace is refused here, which is what makes suspension mean
    something: every route in the product depends on this one, so there is no
    second door to remember to close. The console does not go through it - see
    ``get_current_console_user`` - because closing a workspace must not close the
    console of the person who has to reopen it.
    """
    user = await _resolve_session_user(token=token, db=db)
    if await run_in_threadpool(_suspended_at, db, user.tenant_id) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This workspace is suspended. Ask the people who run the platform to reopen it.",
        )
    return user


async def get_current_console_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(database.get_db),
) -> models.User:
    """
    The console's caller: a real session, and no workspace check.

    Only ``require_owner`` depends on this, and the flag in ``platform_owners``
    is the whole of what it adds. An owner whose own workspace was suspended can
    still reach the console, which is the point: the console is where a suspended
    workspace gets reopened.
    """
    return await _resolve_session_user(token=token, db=db)


class RoleChecker:
    """
    Dependency that allows only the listed role names.

    Usage:
        current_user: models.User = Depends(RoleChecker(["admin"]))

    Returns the authenticated User, so endpoints can use current_user after the
    check. Role names are compared case-insensitively.
    """

    def __init__(self, allowed_roles: Union[str, List[str], None]):
        if allowed_roles is None:
            # Read access: any role may look. A role name outside the three
            # (an older custom role) therefore reads and changes nothing.
            self.allowed_roles = None
        elif isinstance(allowed_roles, str):
            self.allowed_roles = [allowed_roles]
        else:
            self.allowed_roles = list(allowed_roles)

    async def __call__(self, user: models.User = Depends(get_current_user)) -> models.User:
        if not user.role or not user.role.name:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User has no assigned role.",
            )

        if self.allowed_roles is None:
            return user

        if user.role.name.lower() not in {role.lower() for role in self.allowed_roles}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Operation not permitted. Required roles: {self.allowed_roles}",
            )

        return user
