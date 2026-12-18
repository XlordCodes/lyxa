# tests/integration/test_an_admin_can_invite.py
"""
An admin invites somebody, and the refusal names what would have worked.

Inviting is the front door of a multi-tenant product. A report came in that an
admin could not invite at all: POST /auth/users/invite answered 400 "Role not
found in this workspace" with role ids read straight out of the roles table. The
path itself works - what the sentence never said was which role ids this
workspace can actually use, so the next attempt had nothing to go on.

These tests pin both halves: the invitation that succeeds is usable (the invited
person can sign in), and the refusal names the roles this workspace has.
"""
import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


def _admin_role(db_session, tenant_id):
    from app.models.auth import Role

    return db_session.query(Role).filter(Role.tenant_id == tenant_id, Role.name == "admin").one()


async def test_an_admin_invites_a_second_person_and_they_can_sign_in(
    client: AsyncClient, db_session, test_user, auth_headers
):
    role = _admin_role(db_session, test_user.tenant_id)
    email = f"second_{uuid.uuid4().hex[:8]}@example.com"

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "Second Person", "email": email, "role_id": role.id},
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text

    password = res.json()["temporary_password"]
    sign_in = await client.post(
        "/v1/api/auth/token",
        data={"username": email, "password": password},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert sign_in.status_code == 200, sign_in.text
    assert sign_in.json()["access_token"]


async def test_an_invited_person_is_not_asked_to_confirm_an_address_nobody_wrote_to(
    client: AsyncClient, db_session, test_user, auth_headers
):
    """
    The first thing an invited teammate saw was "Confirm your email address",
    with a button that could not work: the account was made with a temporary
    password and no confirmation mail was ever sent. An admin typed the address
    and vouched for it, so it is confirmed.
    """
    role = _admin_role(db_session, test_user.tenant_id)
    email = f"vouched_{uuid.uuid4().hex[:8]}@example.com"

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={"name": "Vouched Person", "email": email, "role_id": role.id},
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text
    assert res.json()["user"]["email_verified"] is True, res.json()

    sign_in = await client.post(
        "/v1/api/auth/token",
        data={"username": email, "password": res.json()["temporary_password"]},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert sign_in.status_code == 200, sign_in.text
    me = await client.get(
        "/v1/api/auth/users/me",
        headers={"Authorization": f"Bearer {sign_in.json()['access_token']}"},
    )
    assert me.json().get("email_verified") is True, me.text


async def test_a_role_from_another_workspace_is_refused_and_names_this_workspaces_roles(
    client: AsyncClient, db_session, test_user, auth_headers
):
    from app.models.auth import Role
    from app.models.tenant import Tenant

    other = Tenant(name=f"Other {uuid.uuid4().hex[:6]}", currency="INR")
    db_session.add(other)
    db_session.commit()
    db_session.refresh(other)
    foreign = Role(tenant_id=other.id, name="admin", description="another workspace's admin")
    db_session.add(foreign)
    db_session.commit()
    db_session.refresh(foreign)

    res = await client.post(
        "/v1/api/auth/users/invite",
        json={
            "name": "Second Person",
            "email": f"foreign_{uuid.uuid4().hex[:6]}@example.com",
            "role_id": foreign.id,
        },
        headers=auth_headers,
    )
    assert res.status_code == 400, res.text
    assert "not available in this workspace" in res.text
    assert "admin, member, viewer" in res.text


async def test_a_role_id_that_does_not_exist_is_answered_without_claiming_a_fact_about_it(
    client: AsyncClient, db_session, test_user, auth_headers
):
    res = await client.post(
        "/v1/api/auth/users/invite",
        json={
            "name": "Second Person",
            "email": f"missing_{uuid.uuid4().hex[:6]}@example.com",
            "role_id": 999999,
        },
        headers=auth_headers,
    )
    assert res.status_code == 400, res.text
    # Under RLS a role from another workspace is invisible here, so "no such
    # role" and "not yours" look identical. The sentence answers the question
    # that was asked - can I use this id here - and does not claim the id does
    # not exist, because it may exist in somebody else's workspace.
    assert "not available in this workspace" in res.text
    assert "no role with id" not in res.text
    assert "admin, member, viewer" in res.text


async def test_an_admin_can_withdraw_an_invitation_and_the_link_stops_working(
    client: AsyncClient, db_session, test_user, auth_headers
):
    """
    Revoke, and the link that was sent stops working.

    The team card says it manages invitations; until this existed the only thing
    an admin could do with a mis-sent link was resend it, which mints another.
    """
    from app.services import invite as invite_service

    role = _admin_role(db_session, test_user.tenant_id)
    email = f"withdrawn_{uuid.uuid4().hex[:8]}@example.com"
    token, row = invite_service.mint(
        db_session, tenant_id=test_user.tenant_id, email=email, role_id=role.id
    )

    revoked = await client.delete(f"/v1/api/auth/users/invites/{row.id}", headers=auth_headers)
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["revoked"] is True

    # The link the person holds no longer works.
    accepted = await client.post(
        "/v1/api/auth/invite/accept",
        json={"token": token, "name": "Withdrawn Person", "password": "Str0ng!Passw0rd9"},
    )
    assert accepted.status_code in (400, 404), accepted.text
    assert "no longer usable" in accepted.text or "no longer open" in accepted.text

    # And it is not offered again as something to resend.
    open_invites = await client.get("/v1/api/auth/users/invites", headers=auth_headers)
    assert open_invites.status_code == 200, open_invites.text
    assert all(i["id"] != row.id for i in open_invites.json())


async def test_withdrawing_an_invitation_twice_says_there_is_nothing_to_withdraw(
    client: AsyncClient, db_session, test_user, auth_headers
):
    from app.services import invite as invite_service

    role = _admin_role(db_session, test_user.tenant_id)
    token, row = invite_service.mint(
        db_session,
        tenant_id=test_user.tenant_id,
        email=f"twice_{uuid.uuid4().hex[:8]}@example.com",
        role_id=role.id,
    )
    first = await client.delete(f"/v1/api/auth/users/invites/{row.id}", headers=auth_headers)
    assert first.status_code == 200, first.text
    second = await client.delete(f"/v1/api/auth/users/invites/{row.id}", headers=auth_headers)
    assert second.status_code == 404, second.text
    assert "nothing to withdraw" in second.json()["detail"]
