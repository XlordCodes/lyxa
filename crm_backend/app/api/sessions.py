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
