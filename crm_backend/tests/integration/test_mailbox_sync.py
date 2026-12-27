# tests/integration/test_mailbox_sync.py
"""
A connected mailbox puts mail on the contact's timeline.

A mail message is an activity, because a timeline is one list of what happened
with this customer whatever carried it. What matters here: the message lands on
the contact whose address it came from, a second sync is a no-op rather than a
duplicate, a stranger's message is kept rather than dropped, and a mailbox whose
grant is gone says so instead of throwing.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.api.mailboxes import get_provider, provider_registry
from app.core.roles import ROLE_ADMIN, ROLE_MEMBER
from app.main import app
from app.models.activity import Activity
from app.models.crm import Contact
from app.services.mailbox_provider import FakeProvider, InboundMessage

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(test_workspace):
    tenant, _roles = test_workspace
    return tenant


def _message(sender: str, provider_id: str = "msg-1") -> InboundMessage:
    return InboundMessage(
        provider_id=provider_id,
        thread_id="thread-1",
        subject="Order 4021",
        from_address=sender,
        to_addresses=["owner@example.com"],
        sent_at=datetime.now(timezone.utc) - timedelta(hours=1),
        body_text="Where is my order?",
    )


@pytest.fixture
def fake():
    provider = FakeProvider()
    app.dependency_overrides[get_provider] = lambda: provider
    app.dependency_overrides[provider_registry] = lambda: {provider.name: provider}
    yield provider
    app.dependency_overrides.pop(get_provider, None)
    app.dependency_overrides.pop(provider_registry, None)


async def _connected(client, headers) -> int:
    """A mailbox connected through the real route, with the fake behind it."""
    started = await client.post("/v1/api/mailboxes/outlook/authorize", headers=headers)
    state = started.json()["authorize_url"].split("state=")[-1]
    created = await client.post(
        "/v1/api/mailboxes/outlook/callback",
        json={"code": "the-code", "state": state},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def test_a_message_lands_on_the_contact_it_came_from_once(
    client, headers_for, make_workspace_user, workspace, fake, db_session
):
    """The second sync is a no-op: the provider's message id is the dedupe key."""
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    headers = headers_for(admin)
    contact = Contact(
        tenant_id=workspace.id, name="Asha", email="Asha@Example.com", owner_id=admin.id
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    fake.messages = [_message("asha@example.com")]
    mailbox_id = await _connected(client, headers)

    first = await client.post(f"/v1/api/mailboxes/{mailbox_id}/sync", headers=headers)
    assert first.status_code == 200, first.text
    assert first.json() == {"created": 1, "skipped": 0, "unmatched": 0}

    second = await client.post(f"/v1/api/mailboxes/{mailbox_id}/sync", headers=headers)
    assert second.json() == {"created": 0, "skipped": 1, "unmatched": 0}

    rows = (
        db_session.query(Activity)
        .filter(Activity.tenant_id == workspace.id, Activity.channel == "email")
        .all()
    )
    assert len(rows) == 1
    assert rows[0].contact_id == contact.id
    assert rows[0].thread_key == "thread-1"
    assert rows[0].body == "Where is my order?"


async def test_a_stranger_is_kept_rather_than_dropped(
    client, headers_for, make_workspace_user, workspace, fake, db_session
):
    """Losing a customer's mail because the address was typed differently is worse."""
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    fake.messages = [_message("nobody@example.com")]
    mailbox_id = await _connected(client, headers_for(admin))

    synced = await client.post(f"/v1/api/mailboxes/{mailbox_id}/sync", headers=headers_for(member))
    assert synced.status_code == 200, synced.text
    assert synced.json() == {"created": 1, "skipped": 0, "unmatched": 1}

    row = (
        db_session.query(Activity)
        .filter(Activity.tenant_id == workspace.id, Activity.channel == "email")
        .one()
    )
    assert row.contact_id is None


async def test_a_revoked_grant_is_a_refusal_not_a_crash(
    client, headers_for, make_workspace_user, workspace, fake, db_session
):
    """A mailbox that stopped working says so on the connection, and writes nothing."""
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    headers = headers_for(admin)
    fake.expires_in = 0
    mailbox_id = await _connected(client, headers)

    fake.refuse = True
    refused = await client.post(f"/v1/api/mailboxes/{mailbox_id}/sync", headers=headers)
    assert refused.status_code == 409, refused.text

    listed = await client.get("/v1/api/mailboxes", headers=headers)
    assert listed.json()[0]["status"] == "error"
    assert listed.json()[0]["last_error"]

    assert (
        db_session.query(Activity)
        .filter(Activity.tenant_id == workspace.id, Activity.channel == "email")
        .count()
        == 0
    )


async def test_another_workspaces_mailbox_cannot_be_synced(
    client, headers_for, make_workspace_user, workspace, fake
):
    admin = make_workspace_user(role=ROLE_ADMIN, tenant_id=workspace.id, name="Admin")
    stranger = make_workspace_user(role=ROLE_ADMIN, name="Stranger")
    mailbox_id = await _connected(client, headers_for(admin))

    refused = await client.post(f"/v1/api/mailboxes/{mailbox_id}/sync", headers=headers_for(stranger))
    made_up = await client.post("/v1/api/mailboxes/999999/sync", headers=headers_for(stranger))
    assert refused.status_code == made_up.status_code == 404
    assert refused.json()["detail"] == made_up.json()["detail"]
