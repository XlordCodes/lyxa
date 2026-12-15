# tests/integration/test_token_revocation.py
"""
A session that is already open has to be able to end.

A token is valid until it expires, and before this nothing else could end it:
removing a teammate, demoting them or changing their password left the token
they already held working for up to thirty minutes. That is the window an
attacker who has a token lives in.

The test that matters is the stale one: a token minted before the change must be
refused, not merely a fresh token accepted. So each case mints a token, changes
the account, and then uses the *old* token.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.models.auth import User

pytestmark = pytest.mark.asyncio


def _token_for(client, user):
    """A token for this user, minted the way the login route mints one."""
    from app.authentication.router import create_access_token

    return create_access_token(
        data={
            "sub": user.email,
            "id": user.id,
            "tenant_id": user.tenant_id,
            "tv": user.token_version or 0,
        }
    )


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


async def test_a_password_change_ends_the_session_that_was_already_open(
    client: AsyncClient, make_workspace_user
):
    """
    Changing your password is also how you get out of a session you no longer
    trust: the token that was minted before the change must stop working.
    """
    user = make_workspace_user(name="Owner")
    old_token = _token_for(client, user)

    # The old token works before the change.
    before = await client.get("/v1/api/auth/users/me", headers=_headers(old_token))
    assert before.status_code == 200, before.text

    changed = await client.put(
        "/v1/api/auth/users/password",
        json={"current_password": "SecurePass123!", "new_password": "AnotherPass123!"},
        headers=_headers(old_token),
    )
    assert changed.status_code == 204, changed.text

    after = await client.get("/v1/api/auth/users/me", headers=_headers(old_token))
    assert after.status_code == 401, (
        "the token minted before the password change has to be refused"
    )

    # And a token minted after it works, so the refusal is about the old
    # session, not about the account being broken.
    refreshed = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": "AnotherPass123!"},
    )
    assert refreshed.status_code == 200, refreshed.text
    fresh = refreshed.json()["access_token"]
    ok = await client.get("/v1/api/auth/users/me", headers=_headers(fresh))
    assert ok.status_code == 200, ok.text


async def test_handing_somebody_a_new_role_ends_their_old_session(
    client: AsyncClient, db_session, make_workspace_user, headers_for, confirm_for
):
    """
    A role change is a change of authority, so the session opened under the old
    authority ends. Otherwise a demotion waits for the token to expire.
    """
    admin = make_workspace_user(role="admin", name="Owner")
    member = make_workspace_user(role="member", tenant_id=admin.tenant_id, name="Ops")

    member_token = _token_for(client, member)
    before = await client.get("/v1/api/contacts", headers=_headers(member_token))
    assert before.status_code == 200, before.text

    assigned = await client.post(
        f"/v1/api/roles/users/{member.id}/assign",
        json={"role_name": "viewer"},
        headers=confirm_for(headers_for(admin)),
    )
    assert assigned.status_code == 200, assigned.text

    after = await client.get("/v1/api/contacts", headers=_headers(member_token))
    assert after.status_code == 401, (
        "the token minted before the role change has to be refused"
    )


async def test_removing_somebody_ends_their_session(
    client: AsyncClient, db_session, make_workspace_user, headers_for, confirm_for
):
    """
    Deleting the row already refused the token, because the lookup finds nothing.
    Pinned here so a future change to that lookup cannot quietly restore it.
    """
    admin = make_workspace_user(role="admin", name="Owner")
    member = make_workspace_user(role="member", tenant_id=admin.tenant_id, name="Leaver")

    member_token = _token_for(client, member)
    assert (await client.get("/v1/api/contacts", headers=_headers(member_token))).status_code == 200

    removed = await client.delete(
        f"/v1/api/auth/users/{member.id}", headers=confirm_for(headers_for(admin))
    )
    assert removed.status_code == 204, removed.text

    after = await client.get("/v1/api/contacts", headers=_headers(member_token))
    assert after.status_code == 401


async def test_a_token_without_a_version_still_works_for_an_unchanged_account(
    client: AsyncClient, db_session, make_workspace_user
):
    """
    Tokens minted before this change carry no version claim.

    They are treated as version 0, which is what every existing account is, so
    the upgrade does not sign everybody out mid-session. The moment anything
    bumps the version, those tokens stop too.
    """
    from app.authentication.router import create_access_token

    user = make_workspace_user(name="Owner")
    legacy = create_access_token(
        data={"sub": user.email, "id": user.id, "tenant_id": user.tenant_id}
    )

    res = await client.get("/v1/api/auth/users/me", headers=_headers(legacy))
    assert res.status_code == 200, res.text

    # One bump and the same token is stale. The bump goes through the fixture's
    # own session: a fresh one has no tenant context, so the row is invisible to
    # it - which is the row-level policy doing its job, not a test problem.
    user.token_version = (user.token_version or 0) + 1
    db_session.commit()

    stale = await client.get("/v1/api/auth/users/me", headers=_headers(legacy))
    assert stale.status_code == 401


async def test_logging_out_ends_the_token_that_asked_to_log_out(
    client: AsyncClient, make_workspace_user
):
    """
    Logging out has to end the session on the server, not just on the screen.

    The button existed and cleared local storage, which left the token valid for
    the rest of its thirty minutes: anybody holding a copy - a shared machine, a
    browser sync, a screenshot of a network tab - could keep using it after the
    person had logged out. This is the test that would have caught it, and it
    fails if the route stops bumping the version.
    """
    user = make_workspace_user(name="Owner")
    token = _token_for(client, user)

    before = await client.get("/v1/api/auth/users/me", headers=_headers(token))
    assert before.status_code == 200, before.text

    out = await client.post("/v1/api/auth/logout", headers=_headers(token))
    assert out.status_code == 204, out.text

    after = await client.get("/v1/api/auth/users/me", headers=_headers(token))
    assert after.status_code == 401, (
        "the token that asked to log out has to be refused afterwards"
    )

    # And signing in again works, so the refusal is about the old session rather
    # than about the account being locked.
    fresh = await client.post(
        "/v1/api/auth/token",
        data={"username": user.email, "password": "SecurePass123!"},
    )
    assert fresh.status_code == 200, fresh.text
    ok = await client.get(
        "/v1/api/auth/users/me", headers=_headers(fresh.json()["access_token"])
    )
    assert ok.status_code == 200, ok.text


async def test_logging_out_needs_a_session(client: AsyncClient):
    """An anonymous logout is refused like any other anonymous request."""
    response = await client.post("/v1/api/auth/logout")
    assert response.status_code == 401, response.text
