# tests/integration/test_mailbox_connect.py
"""
The provider sign-in, tested against a provider that answers from a fixture.

Microsoft cannot be called from here: there is no app registration and no account
to consent with, and third-party sign-ups wait for pre-launch. So the provider is
behind an interface with a fake on the other side, and everything except the HTTP
request itself is exercised: the state is single-use and tied to its workspace, a
replay is refused, the code is exchanged, the tokens are stored encrypted, a
refresh rotates the refresh token, an expired token is refreshed before a read,
and a refusal lands on the connection as a state the screen can show.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.api.mailboxes import get_provider, provider_registry
from app.core.roles import ROLE_ADMIN
from app.core.security import decrypt_value
from app.main import app
from app.models.mailbox_connection import MailboxConnection
from app.services.mailbox_provider import FakeProvider

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(test_workspace):
    tenant, _roles = test_workspace
    return tenant


@pytest.fixture
def fake():
    """The provider the routes see, swapped in place of the real one."""
    provider = FakeProvider()
    app.dependency_overrides[get_provider] = lambda: provider
    app.dependency_overrides[provider_registry] = lambda: {provider.name: provider}
    yield provider
    app.dependency_overrides.pop(get_provider, None)
    app.dependency_overrides.pop(provider_registry, None)


async def _authorize(client, headers) -> str:
    """Start a sign-in and hand back the state, the way a browser would."""
    started = await client.post("/v1/api/mailboxes/outlook/authorize", headers=headers)
    assert started.status_code == 200, started.text
    url = started.json()["authorize_url"]
    return url.split("state=")[-1]


async def test_a_state_is_spent_once_and_a_replay_is_refused(
    client, headers_for, make_workspace_user, workspace, fake
):
    """The state is the whole security of a callback that carries no session."""
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    headers = headers_for(admin)
    state = await _authorize(client, headers)

    first = await client.post(
        "/v1/api/mailboxes/outlook/callback",
        json={"code": "the-code", "state": state},
        headers=headers,
    )
    assert first.status_code == 201, first.text
    assert first.json()["address"] == "owner@example.com"
    assert fake.codes == ["the-code"]

    replay = await client.post(
        "/v1/api/mailboxes/outlook/callback",
        json={"code": "the-code", "state": state},
        headers=headers,
    )
    made_up = await client.post(
        "/v1/api/mailboxes/outlook/callback",
        json={"code": "the-code", "state": "never-issued"},
        headers=headers,
    )
    assert replay.status_code == 400, replay.text
    # A replay and a ticket that never existed are the same answer.
    assert replay.json()["detail"] == made_up.json()["detail"]
    # The code was not exchanged a second time.
    assert fake.codes == ["the-code"]


async def test_another_workspaces_state_is_refused(
    client, headers_for, make_workspace_user, workspace, fake
):
    """A ticket names one workspace, and another workspace's callback cannot spend it."""
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    stranger = make_workspace_user(role=ROLE_ADMIN, name="Stranger")

    state = await _authorize(client, headers_for(admin))

    refused = await client.post(
        "/v1/api/mailboxes/outlook/callback",
        json={"code": "the-code", "state": state},
        headers=headers_for(stranger),
    )
    assert refused.status_code == 400, refused.text
    assert fake.codes == []

    # And the ticket is still usable by the workspace it was minted for.
    allowed = await client.post(
        "/v1/api/mailboxes/outlook/callback",
        json={"code": "the-code", "state": state},
        headers=headers_for(admin),
    )
    assert allowed.status_code == 201, allowed.text


async def test_the_tokens_are_stored_encrypted_and_a_refresh_rotates_them(
    client, headers_for, make_workspace_user, workspace, fake, db_session
):
    """A rotation that kept the old refresh token would break the next refresh."""
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    headers = headers_for(admin)
    # A token that is already at its expiry: the refresh happens before a read,
    # not after the read fails.
    fake.expires_in = 0
    state = await _authorize(client, headers)
    created = await client.post(
        "/v1/api/mailboxes/outlook/callback",
        json={"code": "the-code", "state": state},
        headers=headers,
    )
    assert created.status_code == 201, created.text

    row = db_session.query(MailboxConnection).filter(MailboxConnection.id == created.json()["id"]).one()
    assert row.access_token_enc != "access-token"
    assert decrypt_value(row.access_token_enc) == "access-token"
    assert decrypt_value(row.refresh_token_enc) == "refresh-1"

    refreshed = await client.post(f"/v1/api/mailboxes/{row.id}/refresh", headers=headers)

    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["status"] == "connected", refreshed.json()
    assert fake.refreshes == ["refresh-1"]

    db_session.expire_all()
    row = db_session.query(MailboxConnection).filter(MailboxConnection.id == row.id).one()
    assert decrypt_value(row.refresh_token_enc) == "refresh-1+1"


async def test_a_refused_refresh_is_a_state_not_a_server_error(
    client, headers_for, make_workspace_user, workspace, fake
):
    """A mailbox that stops working has to say so, not throw."""
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    headers = headers_for(admin)
    fake.expires_in = 0
    state = await _authorize(client, headers)
    created = await client.post(
        "/v1/api/mailboxes/outlook/callback",
        json={"code": "the-code", "state": state},
        headers=headers,
    )
    mailbox_id = created.json()["id"]

    # The grant is revoked at the provider.
    fake.refuse = True
    refused = await client.post(f"/v1/api/mailboxes/{mailbox_id}/refresh", headers=headers)
    assert refused.status_code == 200, refused.text
    body = refused.json()
    assert body["status"] == "error"
    assert body["last_error"]

    listed = await client.get("/v1/api/mailboxes", headers=headers)
    assert listed.json()[0]["status"] == "error"


async def test_signing_in_again_updates_the_same_mailbox(
    client, headers_for, make_workspace_user, workspace, fake
):
    """Signing in again is how somebody fixes a mailbox, and it must not duplicate it."""
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    headers = headers_for(admin)

    first_state = await _authorize(client, headers)
    first = await client.post(
        "/v1/api/mailboxes/outlook/callback",
        json={"code": "one", "state": first_state},
        headers=headers,
    )
    second_state = await _authorize(client, headers)
    second = await client.post(
        "/v1/api/mailboxes/outlook/callback",
        json={"code": "two", "state": second_state},
        headers=headers,
    )
    assert second.json()["id"] == first.json()["id"]

    listed = await client.get("/v1/api/mailboxes", headers=headers)
    assert len(listed.json()) == 1
