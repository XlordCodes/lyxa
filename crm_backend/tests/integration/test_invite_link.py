# tests/integration/test_invite_link.py
"""
An invitation that expires, and the fallback for a workspace that cannot email.

Two shapes live on one route, and the tests keep them apart: a workspace with an
email key sends a link and creates no user yet; a workspace without one creates
the account with a temporary password exactly as before. The fallback is not a
nicety - without it a workspace with no email key cannot invite anybody at all.

The email sender is stubbed at the boundary, so the route's own code - the token,
the link, the template context - runs for real.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.models.auth import Role, User
from app.models.invite import Invite
from app.services import invite as invite_service

pytestmark = pytest.mark.asyncio


@pytest.fixture
def sent(monkeypatch):
    """Capture the email the invite route asks for."""
    sent: list[dict] = []

    def _send(self, **kwargs):
        sent.append(kwargs)
        return {"id": "stub"}

    monkeypatch.setattr("app.services.email_service.Emailer.send_mail", _send)
    return sent


@pytest.fixture
def can_email(monkeypatch):
    """A workspace that can send: the platform key stands in for a tenant key."""
    monkeypatch.setattr("app.services.channel_credentials.settings.RESEND_API_KEY", "re_test_key")


@pytest.fixture
def cannot_email(monkeypatch):
    """A workspace with no email key at all."""
    monkeypatch.setattr("app.services.channel_credentials.settings.RESEND_API_KEY", None)


def _member_role(db, tenant_id: int) -> Role:
    return db.query(Role).filter(Role.tenant_id == tenant_id, Role.name == "member").one()


def _link_token(message: dict) -> str:
    return message["context"]["accept_url"].split("token=", 1)[1]


async def test_an_invitation_is_emailed_and_creates_no_user_yet(
    client: AsyncClient, db_session, make_workspace_user, headers_for, confirm_for, sent, can_email
):
    """
    The person appears in the team only when they accept.

    That is what makes the link safe to send: until it is used there is no
    account, no password and nothing to log in with.
    """
    admin = make_workspace_user(role="admin", name="Owner")
    role = _member_role(db_session, admin.tenant_id)
    email = f"new_{uuid.uuid4().hex[:6]}@example.com"

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "New Person", "email": email, "role_id": role.id},
        headers=headers_for(admin),
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["invited"] is True
    assert body["emailed"] is True
    assert body["temporary_password"] is None
    assert body["user"] is None

    assert db_session.query(User).filter(User.email == email).first() is None, (
        "no account exists until the invitation is accepted"
    )
    assert len(sent) == 1
    assert sent[0]["to_email"] == email
    token = _link_token(sent[0])

    accepted = await client.post(
        "/v1/api/auth/invite/accept",
        json={"token": token, "name": "New Person", "password": "TheirOwnPass123!"},
    )
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["email"] == email

    created = db_session.query(User).filter(User.email == email).one()
    assert created.tenant_id == admin.tenant_id
    assert created.role_id == role.id

    # And they can sign in with the password they chose, not one they were sent.
    login = await client.post(
        "/v1/api/auth/token", data={"username": email, "password": "TheirOwnPass123!"}
    )
    assert login.status_code == 200, login.text


async def test_the_invitation_token_is_stored_only_as_a_hash(
    client: AsyncClient, db_session, make_workspace_user, headers_for, sent, can_email
):
    admin = make_workspace_user(role="admin", name="Owner")
    role = _member_role(db_session, admin.tenant_id)
    email = f"hash_{uuid.uuid4().hex[:6]}@example.com"

    await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "New Person", "email": email, "role_id": role.id},
        headers=headers_for(admin),
    )
    token = _link_token(sent[0])

    row = db_session.query(Invite).filter(Invite.email == email).one()
    assert row.token_hash == invite_service.hash_token(token)
    assert token not in row.token_hash


async def test_a_workspace_with_no_email_key_still_gets_a_temporary_password(
    client: AsyncClient, db_session, make_workspace_user, headers_for, sent, cannot_email
):
    """
    The old path, on purpose.

    Without it a workspace with no email key cannot invite anybody at all. The
    response says which shape it got, so nobody mistakes a shared password for a
    link that was sent.
    """
    admin = make_workspace_user(role="admin", name="Owner")
    role = _member_role(db_session, admin.tenant_id)
    email = f"fallback_{uuid.uuid4().hex[:6]}@example.com"

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "Fallback Person", "email": email, "role_id": role.id},
        headers=headers_for(admin),
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["emailed"] is False
    assert body["temporary_password"], "the admin has to have something to hand over"
    assert body["user"]["email"] == email
    assert sent == [], "nothing to send it with"

    # That password works, and it is the only way in until somebody changes it.
    login = await client.post(
        "/v1/api/auth/token",
        data={"username": email, "password": body["temporary_password"]},
    )
    assert login.status_code == 200


async def test_a_link_works_once(
    client: AsyncClient, db_session, make_workspace_user, headers_for, sent, can_email
):
    admin = make_workspace_user(role="admin", name="Owner")
    role = _member_role(db_session, admin.tenant_id)
    email = f"once_{uuid.uuid4().hex[:6]}@example.com"

    await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "New Person", "email": email, "role_id": role.id},
        headers=headers_for(admin),
    )
    token = _link_token(sent[0])

    first = await client.post(
        "/v1/api/auth/invite/accept",
        json={"token": token, "name": "New Person", "password": "FirstChoice123!"},
    )
    assert first.status_code == 201

    second = await client.post(
        "/v1/api/auth/invite/accept",
        json={"token": token, "name": "Impostor", "password": "SecondChoice123!"},
    )
    assert second.status_code == 400, "a used invitation has to be refused"


async def test_an_expired_invitation_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for, sent, can_email
):
    admin = make_workspace_user(role="admin", name="Owner")
    role = _member_role(db_session, admin.tenant_id)
    email = f"late_{uuid.uuid4().hex[:6]}@example.com"

    await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "New Person", "email": email, "role_id": role.id},
        headers=headers_for(admin),
    )
    token = _link_token(sent[0])

    row = db_session.query(Invite).filter(Invite.email == email).one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    res = await client.post(
        "/v1/api/auth/invite/accept",
        json={"token": token, "name": "New Person", "password": "TooLatePass123!"},
    )
    assert res.status_code == 400
    assert "no longer usable" in res.json()["detail"]


async def test_resending_retires_the_old_link(
    client: AsyncClient, db_session, make_workspace_user, headers_for, sent, can_email
):
    """
    A link that was forwarded, or sat in a mailbox somebody else can read, stops
    working the moment a fresh one is sent.
    """
    admin = make_workspace_user(role="admin", name="Owner")
    role = _member_role(db_session, admin.tenant_id)
    email = f"again_{uuid.uuid4().hex[:6]}@example.com"

    first = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "New Person", "email": email, "role_id": role.id},
        headers=headers_for(admin),
    )
    old_token = _link_token(sent[0])

    resent = await client.post(
        f"/v1/api/auth/users/invite/{first.json()['invite_id']}/resend",
        headers=headers_for(admin),
    )
    assert resent.status_code == 200, resent.text
    new_token = _link_token(sent[1])
    assert new_token != old_token

    stale = await client.post(
        "/v1/api/auth/invite/accept",
        json={"token": old_token, "name": "New Person", "password": "StaleChoice123!"},
    )
    assert stale.status_code == 400

    fresh = await client.post(
        "/v1/api/auth/invite/accept",
        json={"token": new_token, "name": "New Person", "password": "FreshChoice123!"},
    )
    assert fresh.status_code == 201


async def test_an_invitation_for_an_address_that_now_has_an_account_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for, sent, can_email
):
    """
    Somebody may have been added directly between the invite and the accept.

    Accepting then would either overwrite an account or create a second one for
    the same address; it refuses and says what to do instead.
    """
    admin = make_workspace_user(role="admin", name="Owner")
    role = _member_role(db_session, admin.tenant_id)
    email = f"taken_{uuid.uuid4().hex[:6]}@example.com"

    await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "New Person", "email": email, "role_id": role.id},
        headers=headers_for(admin),
    )
    token = _link_token(sent[0])

    db_session.add(
        User(
            tenant_id=admin.tenant_id,
            name="Already Here",
            email=email,
            role_id=role.id,
            hashed_password="x",
        )
    )
    db_session.commit()

    res = await client.post(
        "/v1/api/auth/invite/accept",
        json={"token": token, "name": "New Person", "password": "LateArrival123!"},
    )
    assert res.status_code == 400
    assert "already exists" in res.json()["detail"]


async def test_a_role_from_another_workspace_cannot_be_invited(
    client: AsyncClient, db_session, make_workspace_user, headers_for, can_email, sent
):
    """A role is a workspace-scoped grant; another workspace's role is not assignable."""
    admin = make_workspace_user(role="admin", name="Owner")
    stranger = make_workspace_user(role="admin", name="Stranger")
    foreign_role = _member_role(db_session, stranger.tenant_id)

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={
            "name": "Somebody",
            "email": f"cross_{uuid.uuid4().hex[:6]}@example.com",
            "role_id": foreign_role.id,
        },
        headers=headers_for(admin),
    )
    assert res.status_code == 400
    # The refusal says which workspace the role belongs to and which roles this
    # one can invite as, because "Role not found" left an admin with nothing.
    assert "not available in this workspace" in res.json()["detail"]
    assert "admin, member, viewer" in res.json()["detail"]
    assert sent == []
