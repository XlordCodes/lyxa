# tests/integration/test_removing_a_teammate.py
"""
Removing somebody from the workspace, including the sessions they hold.

The failure this is written against: DELETE /auth/users/{id} answered 500 with
"null value in column user_id of relation user_sessions" for anyone who had ever
signed in, because SQLAlchemy nulled the session rows instead of letting the
database cascade. The person stayed, and their token kept working. Offboarding
was broken for exactly the people it applies to.
"""

import pytest

from app.models.auth import User

pytestmark = pytest.mark.asyncio


async def test_a_member_with_two_live_sessions_is_removed_and_their_tokens_die(
    client, db_session, make_workspace_user, headers_for, confirm_for
):
    admin = make_workspace_user()
    member = make_workspace_user(role="member", tenant_id=admin.tenant_id)
    admin_headers = headers_for(admin)
    member_headers = headers_for(member)

    # Two live sessions, which is the case that used to fail.
    for _ in range(2):
        signed_in = await client.post(
            "/v1/api/auth/token",
            data={
                "username": member.email,
                "password": "SecurePass123!",
                "grant_type": "password",
            },
        )
        assert signed_in.status_code == 200, signed_in.text

    removed = await client.delete(
        f"/v1/api/auth/users/{member.id}", headers=confirm_for(admin_headers)
    )

    assert removed.status_code == 204, removed.text

    db_session.expire_all()
    assert db_session.query(User).filter(User.id == member.id).first() is None

    # The token they were holding is dead: the account is gone.
    after = await client.get("/v1/api/auth/users/me", headers=member_headers)
    assert after.status_code == 401
