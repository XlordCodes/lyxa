# app/api/mailboxes.py
"""
The workspace's own mail account, connected so its threads can reach contacts.

Nothing here reads mail and nothing here sends: a connection is a row with the
provider, the address and the tokens, and the sync is a later step. The tokens
are written encrypted and never returned - no response model in this file has a
field for one, and the sweep in the tests asserts the plaintext appears nowhere
in a response body.

Connecting or disconnecting is an admin's: it hands the workspace's key to a
provider and takes it away again, which is a workspace credential the way the
sending keys are. Reading the list is any role's, because it says which mailbox
the workspace already reads, not what is in it.
"""
from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.authentication.deps import get_current_user
from app.core.permissions import require_admin, require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.models.mailbox_connection import MailboxConnection
from app.services import mailbox_connect, mailbox_sync
from app.services.mailbox_provider import MailboxProvider, MailboxRefused, provider_for

router = APIRouter()

# A closed pair, checked here rather than by a free string: the sync worker
# branches on it, and a third value would be a provider nobody wrote a branch for.
PROVIDERS = ("gmail", "outlook")


class MailboxOut(BaseModel):
    """A connection as a client sees it: no token, no refresh token, no column."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    provider: str
    address: str
    scopes: Optional[str] = None
    status: str
    last_synced_at: Optional[datetime] = None
    # When the access token stops working, and the provider's words the last time
    # it refused. A screen shows a mailbox that stopped syncing; it never shows a
    # token, and no field here can carry one.
    expires_at: Optional[datetime] = None
    last_error: Optional[str] = None
    created_at: Optional[datetime] = None


class MailboxIn(BaseModel):
    provider: str = Field(..., pattern="^(gmail|outlook)$")
    address: str = Field(..., min_length=3, max_length=320)
    access_token: str = Field(..., min_length=1)
    refresh_token: Optional[str] = None
    scopes: Optional[str] = Field(None, max_length=500)


class SyncOut(BaseModel):
    """What one sync did, in counts: nothing here is a message body."""

    created: int
    skipped: int
    unmatched: int


class MailboxDisconnected(BaseModel):
    """Typed rather than a bare dict, so a new column cannot leak by default."""

    status: str


class AuthorizeOut(BaseModel):
    """Where to send the person, and nothing else: the state is inside the URL."""

    authorize_url: str


class CallbackIn(BaseModel):
    code: str = Field(..., min_length=1)
    state: str = Field(..., min_length=1)


def provider_registry() -> Dict[str, MailboxProvider]:
    """
    Every provider this build can connect, by name.

    A dependency so a test can hand in the fake: the refresh route has to find the
    provider from the mailbox's own row, not from the path, and it still has to be
    the one the test replaced.
    """
    return {name: provider_for(name) for name in PROVIDERS if name == "outlook"}


def get_provider(provider: str) -> MailboxProvider:
    """
    The provider named in the path.

    A dependency rather than a call inside the handler, so a test can hand in the
    fake and everything except the HTTP request itself is exercised.
    """
    try:
        return provider_for(provider)
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That mail provider is not one this workspace can connect.",
        )


def _live(db: Session, tenant_id: int):
    return db.query(MailboxConnection).filter(
        MailboxConnection.tenant_id == tenant_id,
        MailboxConnection.deleted_at.is_(None),
    )


@router.get("", response_model=List[MailboxOut])
def list_mailboxes(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """The mailboxes this workspace reads, by address."""
    return _live(db, current_user.tenant_id).order_by(MailboxConnection.address).all()


@router.post("", response_model=MailboxOut, status_code=status.HTTP_201_CREATED)
def connect_mailbox(
    payload: MailboxIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Record a connection the provider has already granted.

    The address is lower-cased because one mailbox written two ways is still one
    mailbox, and a second connection to the same address would sync it twice.
    """
    address = payload.address.strip().lower()
    existing = _live(db, current_user.tenant_id).filter(
        MailboxConnection.address == address
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That mailbox is already connected.",
        )

    mailbox = MailboxConnection(
        tenant_id=current_user.tenant_id,
        provider=payload.provider,
        address=address,
        scopes=payload.scopes,
        status="connected",
        created_by=current_user.id,
    )
    mailbox.access_token = payload.access_token
    mailbox.refresh_token = payload.refresh_token
    db.add(mailbox)
    db.commit()
    db.refresh(mailbox)
    return mailbox


@router.delete("/{mailbox_id}", response_model=MailboxDisconnected, status_code=status.HTTP_200_OK)
def disconnect_mailbox(
    mailbox_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Stop reading this mailbox. The threads already filed stay filed.

    Another workspace's id, and one already disconnected, are the same answer:
    there is no live mailbox of yours with that id.
    """
    mailbox = _live(db, current_user.tenant_id).filter(MailboxConnection.id == mailbox_id).first()
    if mailbox is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mailbox not found")
    mailbox.deleted_at = datetime.now(timezone.utc)
    mailbox.access_token_enc = ""
    mailbox.refresh_token_enc = None
    db.add(mailbox)
    db.commit()
    return MailboxDisconnected(status="disconnected")


@router.post("/{provider}/authorize", response_model=AuthorizeOut)
def start_mailbox_sign_in(
    provider: MailboxProvider = Depends(get_provider),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Mint a one-use ticket and hand back where to send the person.

    The ticket names this workspace and is spent the first time it comes back,
    which is the whole security of the callback: it arrives with no session.
    """
    url = mailbox_connect.start(db, current_user.tenant_id, provider, current_user.id)
    return AuthorizeOut(authorize_url=url)


@router.post("/{provider}/callback", response_model=MailboxOut, status_code=status.HTTP_201_CREATED)
def finish_mailbox_sign_in(
    payload: CallbackIn,
    provider: MailboxProvider = Depends(get_provider),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Exchange the code and store the tokens, encrypted.

    A ticket that is unknown, expired, another workspace's or already spent is one
    answer: this sign-in cannot be completed. A provider that refuses is a 400
    with its own words, not a 500.
    """
    try:
        mailbox = mailbox_connect.finish(
            db, current_user.tenant_id, provider, payload.state, payload.code, current_user.id
        )
    except mailbox_connect.StateRefused as refused:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(refused))
    except MailboxRefused as refused:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(refused))
    return mailbox


@router.post("/{mailbox_id}/refresh", response_model=MailboxOut)
def refresh_mailbox(
    mailbox_id: int,
    registry: Dict[str, MailboxProvider] = Depends(provider_registry),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Get a new access token now, or record that the provider refused.

    A refusal is not a 500 and not a silent nothing: the connection goes to error
    with the provider's words, so the screen can say a mailbox needs signing in
    again instead of showing one that looks connected and is not.
    """
    mailbox = _live(db, current_user.tenant_id).filter(MailboxConnection.id == mailbox_id).first()
    if mailbox is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mailbox not found")

    provider = registry.get(mailbox.provider)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That mail provider is not one this workspace can connect.",
        )
    try:
        mailbox_connect.access_token(db, mailbox, provider)
    except MailboxRefused:
        pass
    db.refresh(mailbox)
    return mailbox


@router.post("/{mailbox_id}/sync", response_model=SyncOut)
def sync_mailbox(
    mailbox_id: int,
    registry: Dict[str, MailboxProvider] = Depends(provider_registry),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Read the mailbox and put what is new on the timeline.

    A provider that refuses is not a 500: the connection is marked as needing a
    sign-in, and the caller is told so with the counts it managed.
    """
    mailbox = _live(db, current_user.tenant_id).filter(MailboxConnection.id == mailbox_id).first()
    if mailbox is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mailbox not found")

    provider = registry.get(mailbox.provider)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That mail provider is not one this workspace can connect.",
        )

    try:
        counts = mailbox_sync.sync(db, mailbox, provider)
    except MailboxRefused:
        # access_token has already put the reason on the connection.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This mailbox needs signing in again.",
        )
    return SyncOut(**counts)
