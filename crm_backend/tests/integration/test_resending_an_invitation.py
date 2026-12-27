"""
An admin whose invitation was lost can send it again.

The resend route existed and needed an invite id, and nothing in the product
listed an open invitation - so the one action that fixes a filtered email had no
way in. This covers the read route that gives it an id, and the resend itself
retiring the old link.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.auth import Role
from app.models.invite import Invite

pytestmark = pytest.mark.asyncio


@pytest.fixture
def sent(monkeypatch):
    """The workspace can send, and the email is captured rather than sent."""
    monkeypatch.setattr("app.services.channel_credentials.settings.RESEND_API_KEY", "re_test_key")
    sent: list[dict] = []

    def _send(self, **kwargs):
        sent.append(kwargs)
        return {"id": "stub"}

    monkeypatch.setattr("app.services.email_service.Emailer.send_mail", _send)
    return sent


def _invite(db: Session, tenant_id: int, *, expires_in: int = 3600, used: bool = False) -> Invite:
    now = datetime.now(timezone.utc)
    # This workspace's own role, looked up rather than assumed. role_id=1 used to
    # work because an earlier test's workspace had left role 1 behind in the
    # database - a dependency on another test's leftovers, which is exactly what
    # the fixtures that commit now clean up.
    first_role = (
        db.query(Role.id).filter(Role.tenant_id == tenant_id).order_by(Role.id).first()
    )
    role_id = first_role[0] if first_role else None
    assert role_id is not None, "this workspace has no roles, so an invite cannot name one"
    row = Invite(
        tenant_id=tenant_id,
        email=f"invitee_{uuid.uuid4().hex[:6]}@example.com",
        role_id=role_id,
        token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        expires_at=now + timedelta(seconds=expires_in),
        used_at=now if used else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


async def test_open_invitations_are_listed_and_can_be_resent(
    client: AsyncClient, auth_headers, db_session, test_user, sent
):
    open_row = _invite(db_session, test_user.tenant_id)
    expired = _invite(db_session, test_user.tenant_id, expires_in=-60)
    used = _invite(db_session, test_user.tenant_id, used=True)
    # The resend deletes the row it replaces, so the ids are held here rather
    # than read off the objects afterwards.
    open_id, expired_id, used_id = open_row.id, expired.id, used.id

    listing = await client.get("/v1/api/auth/users/invites", headers=auth_headers)
    assert listing.status_code == 200, listing.text
    ids = [row["id"] for row in listing.json()]
    assert open_id in ids
    assert expired_id not in ids, "an expired invitation is not something to resend"
    assert used_id not in ids, "an accepted invitation is a person, not an invitation"

    resent = await client.post(
        f"/v1/api/auth/users/invite/{open_id}/resend", headers=auth_headers
    )
    assert resent.status_code == 200, resent.text
    fresh_id = resent.json()["invite_id"]
    assert fresh_id != open_id, "a resend mints a new invitation, it does not reuse the old one"
    assert sent, "the resent invitation sent no email"

    # The old link is retired: it is no longer in the list an admin sees, and
    # only the new one is.
    after = await client.get("/v1/api/auth/users/invites", headers=auth_headers)
    ids_after = [row["id"] for row in after.json()]
    assert fresh_id in ids_after
    assert open_id not in ids_after, "the resent link's predecessor is still open"
