# tests/integration/test_invite_existing_account.py
"""
Inviting an address that already has an account.

One address belongs to one account: the users table is keyed by email globally.
The invite route used to hand the address straight to account creation, so an
address that already existed reached the unique index and answered 500 - and on
the email path it minted a link that the accept route then refused, telling the
admin the invitation had gone out when it could never be used.

Both shapes are covered because they fail differently, and the answer says which
case it is: a member of this workspace is a different fact from an account
somewhere else.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.models.auth import Role, User
from app.models.invite import Invite

pytestmark = pytest.mark.asyncio


@pytest.fixture
def cannot_email(monkeypatch):
    """The fallback path: no email key, the account is created now."""
    monkeypatch.setattr("app.services.channel_credentials.settings.RESEND_API_KEY", None)


@pytest.fixture
def can_email(monkeypatch):
    """The link path: an invitation row and an email, no account yet."""
    monkeypatch.setattr("app.services.channel_credentials.settings.RESEND_API_KEY", "re_test_key")


@pytest.fixture
def sent(monkeypatch):
    sent: list[dict] = []

    def _send(self, **kwargs):
        sent.append(kwargs)
        return {"id": "stub"}

    monkeypatch.setattr("app.services.email_service.Emailer.send_mail", _send)
    return sent


def _member_role(db, tenant_id: int) -> Role:
    return db.query(Role).filter(Role.tenant_id == tenant_id, Role.name == "member").one()


async def test_inviting_a_member_of_this_workspace_says_so(
    client: AsyncClient, db_session, make_workspace_user, headers_for, cannot_email
):
    """
    The fallback path used to answer 500 here, from the unique index rather than
    from anything that had been decided.
    """
    admin = make_workspace_user(role="admin", name="Owner")
    colleague = make_workspace_user(role="member", name="Colleague", tenant_id=admin.tenant_id)
    role = _member_role(db_session, admin.tenant_id)

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "Colleague Again", "email": colleague.email, "role_id": role.id},
        headers=headers_for(admin),
    )

    assert res.status_code == 409, res.text
    assert "already a member of this workspace" in res.json()["detail"]

    # And nothing was written: the same address still has exactly one account.
    assert db_session.query(User).filter(User.email == colleague.email).count() == 1


async def test_inviting_an_address_that_lives_in_another_workspace_says_that(
    client: AsyncClient, db_session, make_workspace_user, headers_for, cannot_email
):
    """
    The other case, and a different sentence: the address exists, but not here.
    Telling an admin "already a member" would send them looking in the wrong
    team list.
    """
    admin = make_workspace_user(role="admin", name="Owner")
    role = _member_role(db_session, admin.tenant_id)

    elsewhere = f"other_{uuid.uuid4().hex[:8]}@example.com"
    registered = await client.post(
        "/v1/api/auth/register",
        json={"email": elsewhere, "password": "TheirOwnPass123!", "name": "Other Workspace"},
    )
    assert registered.status_code in (200, 201), registered.text

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "Other Workspace", "email": elsewhere, "role_id": role.id},
        headers=headers_for(admin),
    )

    assert res.status_code == 409, res.text
    assert "another workspace" in res.json()["detail"]


async def test_the_link_path_does_not_mint_an_invitation_it_would_have_to_refuse(
    client: AsyncClient, db_session, make_workspace_user, headers_for, sent, can_email
):
    """
    With email configured the route used to write an invitation row and send the
    link; the accept route then refused it because the account already existed.
    The admin was told the invitation had gone out. Nothing should be minted.
    """
    admin = make_workspace_user(role="admin", name="Owner")
    colleague = make_workspace_user(role="member", name="Colleague", tenant_id=admin.tenant_id)
    role = _member_role(db_session, admin.tenant_id)

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "Colleague Again", "email": colleague.email, "role_id": role.id},
        headers=headers_for(admin),
    )

    assert res.status_code == 409, res.text
    assert sent == [], "no email may be sent for an invitation that cannot be accepted"
    live = db_session.query(Invite).filter(Invite.email == colleague.email.lower()).all()
    assert live == [], "no invitation row may be left behind"
