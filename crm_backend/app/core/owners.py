# app/core/owners.py
"""
Who may use the console, and the one dependency that answers it.

The flag is a row in ``platform_owners`` naming a user, not a role: a role is
granted inside one workspace by that workspace's admin, and this flag must not be
grantable from any workspace at all. So ``require_owner`` asks the table, and
nothing about the caller's role_name is consulted - a workspace whose admin named
a role "owner" still gets refused.

It refuses rather than authenticates: the session has to be real first
(``get_current_console_user``), and then the row decides. A caller with no session
gets 401 from the authentication dependency; a caller with a session but no row
gets 403.

It asks the console's resolver rather than ``get_current_user`` on purpose: that
one refuses a suspended workspace, and an owner whose own workspace is suspended
has to be able to reach the console - it is where a workspace gets reopened.
"""

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app import database, models
from app.authentication.deps import get_current_console_user


def is_owner(db: Session, user_id: int) -> bool:
    """Whether this user holds the flag. One query, no role consulted."""
    return (
        db.query(models.PlatformOwner)
        .filter(models.PlatformOwner.user_id == user_id)
        .first()
        is not None
    )


def require_owner(
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(get_current_console_user),
) -> models.User:
    """The caller, if they hold the console flag; otherwise 403."""
    if not is_owner(db, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This is the platform console. Your account does not have access to it.",
        )
    return current_user
