# tests/integration/test_permission_changes.py
"""
A permission change takes effect on the next request, not on the next login.

The audit's case: downgrade a user, then call an admin endpoint with the token
they already hold. A token that carries the role would keep working until it
expires, so the role has to be read per request - which it is, from the user
row - and this test holds that in place.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.core.roles import seed_workspace_roles
from app.models.auth import User

pytestmark = pytest.mark.asyncio

ADMIN_ONLY = ("GET", "/v1/api/auth/tenant/users")


async def _set_role(db_session, user_id: int, role: str) -> None:
    user = db_session.query(User).filter(User.id == user_id).one()
    roles = seed_workspace_roles(db_session, user.tenant_id)
    user.role_id = roles[role].id
    db_session.add(user)
    db_session.commit()


async def test_a_downgrade_applies_to_the_token_already_held(
    client: AsyncClient, make_workspace_user, headers_for, db_session
):
    member = make_workspace_user(role="member", name="Promoted Later")
    headers = headers_for(member)
    method, path = ADMIN_ONLY

    refused = await client.request(method, path, headers=headers)
    assert refused.status_code == 403, refused.text

    # Promoted: the same token now works, with no new login.
    await _set_role(db_session, member.id, "admin")
    allowed = await client.request(method, path, headers=headers)
    assert allowed.status_code == 200, allowed.text

    # Demoted again: the same token stops working immediately.
    await _set_role(db_session, member.id, "viewer")
    refused_again = await client.request(method, path, headers=headers)
    assert refused_again.status_code == 403, refused_again.text


async def test_a_downgrade_stops_a_write_on_the_next_request(
    client: AsyncClient, make_workspace_user, headers_for, db_session
):
    member = make_workspace_user(role="member", name="Writer")
    headers = headers_for(member)

    created = await client.post(
        "/v1/api/contacts",
        json={"name": "Before Downgrade", "phone": f"+1555{uuid.uuid4().int % 10_000_000:07d}"},
        headers=headers,
    )
    assert created.status_code == 201, created.text

    await _set_role(db_session, member.id, "viewer")

    refused = await client.post(
        "/v1/api/contacts",
        json={"name": "After Downgrade", "phone": f"+1555{uuid.uuid4().int % 10_000_000:07d}"},
        headers=headers,
    )
    assert refused.status_code == 403, refused.text
