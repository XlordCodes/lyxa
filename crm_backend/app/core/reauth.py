# app/core/reauth.py
"""
Re-authentication for the actions that cannot be undone.

A stolen session token is enough to do everything a person can do, and the worst
of those - deleting a customer, erasing a conversation, handing somebody a role -
are the ones a person would not notice until later. Asking for the password again
on those few routes puts a second factor in the way of the destructive half of
the product without putting one in the way of the daily half.

The password travels in ``X-Confirm-Password`` and is checked against the
caller's own hash. It is never logged, never stored, and not kept after the
request. A missing password and a wrong one are both refusals: the action does
not happen, and the message says which.
"""

from typing import Optional

from fastapi import HTTPException, status

from app.authentication.hashing import verify_password
from app.models.auth import User

#: The header a caller puts their password in for these routes.
CONFIRM_HEADER = "X-Confirm-Password"

MISSING = (
    "This action deletes a record or changes who can do what, so it needs your "
    f"password again. Send it in the {CONFIRM_HEADER} header."
)

WRONG = (
    "That password does not match, so nothing was changed. This needs your own "
    "password, not a colleague's."
)


def require_password(user: User, password: Optional[str]) -> None:
    """
    Refuse unless the caller has just proved it is them.

    Fail-closed: no password, an empty one, or a hash that cannot be read all
    end in a refusal rather than in the action going ahead.
    """
    if not password:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MISSING)
    stored = getattr(user, "hashed_password", None)
    if not stored or not verify_password(password, stored):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=WRONG)
