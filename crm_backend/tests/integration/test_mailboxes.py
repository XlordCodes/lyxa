# tests/integration/test_mailboxes.py
"""
A workspace connects its own mailbox.

The three things worth proving here are the three that would cost the workspace
something if they were wrong: the token is encrypted at rest and appears in no
response, only an admin can hand the workspace's key to a provider or take it
away, and another workspace's connection is not visible from here.
"""
import pytest

from app.core.roles import ROLE_ADMIN, ROLE_MEMBER, ROLE_VIEWER
from app.core.security import decrypt_value
from app.models.mailbox_connection import MailboxConnection

pytestmark = pytest.mark.asyncio

TOKEN = "ya29.a0AfB_byC-secret-value"


@pytest.fixture
def workspace(test_workspace):
    tenant, _roles = test_workspace
    return tenant


async def test_the_token_is_stored_encrypted_and_never_returned(
    client, headers_for, make_workspace_user, workspace, db_session
):
    """A mailbox token is a key to an inbox: encrypted in the row, absent from every body."""
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")

    created = await client.post(
        "/v1/api/mailboxes",
        json={
            "provider": "gmail",
            "address": "Owner@Example.com",
            "access_token": TOKEN,
            "refresh_token": "1//refresh-secret",
            "scopes": "https://www.googleapis.com/auth/gmail.readonly",
        },
        headers=headers_for(admin),
    )
    assert created.status_code == 201, created.text
    body = created.json()

    # The address is one mailbox however it is spelled.
    assert body["address"] == "owner@example.com"
    assert body["status"] == "connected"
    assert "access_token" not in body and "refresh_token" not in body
    assert TOKEN not in created.text

    row = (
        db_session.query(MailboxConnection)
        .filter(MailboxConnection.id == body["id"])
        .one()
    )
    assert row.access_token_enc != TOKEN
    assert decrypt_value(row.access_token_enc) == TOKEN
    assert row.refresh_token_enc != "1//refresh-secret"

    listed = await client.get("/v1/api/mailboxes", headers=headers_for(admin))
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()] == [body["id"]]
    assert TOKEN not in listed.text


async def test_a_member_cannot_connect_or_disconnect(
    client, headers_for, make_workspace_user, workspace
):
    """Handing the workspace's key to a provider is an admin's decision."""
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")

    refused = await client.post(
        "/v1/api/mailboxes",
        json={"provider": "outlook", "address": "member@example.com", "access_token": TOKEN},
        headers=headers_for(member),
    )
    assert refused.status_code == 403, refused.text

    created = await client.post(
        "/v1/api/mailboxes",
        json={"provider": "gmail", "address": "admin@example.com", "access_token": TOKEN},
        headers=headers_for(admin),
    )
    mailbox_id = created.json()["id"]

    # A member can read the list: it says which mailbox the workspace reads, not what is in it.
    listed = await client.get("/v1/api/mailboxes", headers=headers_for(member))
    assert listed.status_code == 200, listed.text

    refused = await client.delete(
        f"/v1/api/mailboxes/{mailbox_id}", headers=headers_for(member)
    )
    assert refused.status_code == 403, refused.text
    still = await client.get("/v1/api/mailboxes", headers=headers_for(admin))
    assert [row["id"] for row in still.json()] == [mailbox_id]


async def test_a_viewer_can_read_the_list_and_change_nothing(
    client, headers_for, make_workspace_user, workspace
):
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")

    listed = await client.get("/v1/api/mailboxes", headers=headers_for(viewer))
    assert listed.status_code == 200, listed.text
    assert listed.json() == []

    refused = await client.post(
        "/v1/api/mailboxes",
        json={"provider": "gmail", "address": "viewer@example.com", "access_token": TOKEN},
        headers=headers_for(viewer),
    )
    assert refused.status_code == 403, refused.text


async def test_another_workspaces_mailbox_is_not_found(
    client, headers_for, make_workspace_user, workspace
):
    """A stranger's id answers like a made-up one, and the row is untouched."""
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    stranger = make_workspace_user(role=ROLE_ADMIN, name="Stranger")

    created = await client.post(
        "/v1/api/mailboxes",
        json={"provider": "gmail", "address": "admin@example.com", "access_token": TOKEN},
        headers=headers_for(admin),
    )
    mailbox_id = created.json()["id"]

    foreign = await client.delete(
        f"/v1/api/mailboxes/{mailbox_id}", headers=headers_for(stranger)
    )
    made_up = await client.delete(
        "/v1/api/mailboxes/999999", headers=headers_for(stranger)
    )
    assert foreign.status_code == made_up.status_code == 404
    # The same body, apart from the per-request id the middleware stamps on every answer.
    assert foreign.json()["detail"] == made_up.json()["detail"]

    still = await client.get("/v1/api/mailboxes", headers=headers_for(admin))
    assert [row["id"] for row in still.json()] == [mailbox_id]


async def test_the_same_address_is_not_connected_twice(
    client, headers_for, make_workspace_user, workspace
):
    """A second connection to one address would sync it twice."""
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    body = {"provider": "gmail", "address": "owner@example.com", "access_token": TOKEN}

    first = await client.post("/v1/api/mailboxes", json=body, headers=headers_for(admin))
    assert first.status_code == 201, first.text

    again = await client.post(
        "/v1/api/mailboxes",
        json={**body, "address": "OWNER@example.com"},
        headers=headers_for(admin),
    )
    assert again.status_code == 409, again.text

    # Disconnected, the address can be connected again: the old row's tokens are gone.
    disconnected = await client.delete(
        f"/v1/api/mailboxes/{first.json()['id']}", headers=headers_for(admin)
    )
    assert disconnected.status_code == 200, disconnected.text
    assert disconnected.json() == {"status": "disconnected"}

    reconnect = await client.post("/v1/api/mailboxes", json=body, headers=headers_for(admin))
    assert reconnect.status_code == 201, reconnect.text
    assert reconnect.json()["id"] != first.json()["id"]
