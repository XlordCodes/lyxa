# tests/integration/test_send_idempotency.py
"""
A retried send does not send twice.

A client that times out waiting for an answer cannot tell whether the message
left, so it retries. Without a key the customer gets the same message twice; with
one, the retry is answered with the first response and the provider is called
once.
"""

import uuid
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient

from app.models.tenant import Tenant

pytestmark = pytest.mark.asyncio


@pytest.fixture
def whatsapp_ready(db_session, test_user):
    """Credentials, a customer for the number, and consent to reply to them."""
    from app.models.crm import Contact
    from app.services.consent_service import ConsentService

    tenant = db_session.query(Tenant).filter(Tenant.id == test_user.tenant_id).one()
    tenant.wa_phone_number_id = "109900000000001"
    tenant.wa_access_token = "EAAG_test"
    db_session.add(tenant)
    db_session.commit()

    contact = Contact(
        tenant_id=test_user.tenant_id,
        name="Idempotency Customer",
        phone="+919000000123",
        owner_id=test_user.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    ConsentService(db_session).record(
        test_user.tenant_id, contact.id, "whatsapp", "service", "granted",
        basis="inbound", note="they wrote in first",
    )
    return tenant


def _send_text(client, headers, key=None, message="Your order is ready"):
    send_headers = dict(headers)
    if key:
        send_headers["Idempotency-Key"] = key
    return client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+919000000123", "message": message, "purpose": "service"},
        headers=send_headers,
    )


async def test_the_same_key_sends_once_and_answers_the_same_way(
    client: AsyncClient, auth_headers, db_session, test_user, whatsapp_ready, monkeypatch
):
    from app.services.chat_service import ChatService

    # A customer who wrote in, so consent and the 24-hour window both hold.
    service = ChatService(db_session)
    service.save_incoming(test_user.tenant_id, "+919000000123", "hello", message_id=f"wamid.{uuid.uuid4().hex}")

    provider = AsyncMock(return_value={"messages": [{"id": "wamid.out.1"}]})
    monkeypatch.setattr("app.api.whatsapp.whatsapp_client.send_text_message", provider)

    key = f"key-{uuid.uuid4().hex}"
    first = await _send_text(client, auth_headers, key)
    assert first.status_code == 200, first.text

    second = await _send_text(client, auth_headers, key)
    assert second.status_code == 200, second.text

    assert provider.await_count == 1, "the retry reached the provider"
    assert second.json()["message_id"] == first.json()["message_id"]


async def test_the_same_key_with_a_different_message_is_refused(
    client: AsyncClient, auth_headers, db_session, test_user, whatsapp_ready, monkeypatch
):
    from app.services.chat_service import ChatService

    service = ChatService(db_session)
    service.save_incoming(test_user.tenant_id, "+919000000123", "hello", message_id=f"wamid.{uuid.uuid4().hex}")

    provider = AsyncMock(return_value={"messages": [{"id": "wamid.out.2"}]})
    monkeypatch.setattr("app.api.whatsapp.whatsapp_client.send_text_message", provider)

    key = f"key-{uuid.uuid4().hex}"
    assert (await _send_text(client, auth_headers, key)).status_code == 200

    reused = await _send_text(client, auth_headers, key, message="A different message entirely")
    assert reused.status_code == 409, reused.text
    assert "different request" in reused.json()["detail"]
    assert provider.await_count == 1


async def test_without_a_key_nothing_changes(
    client: AsyncClient, auth_headers, db_session, test_user, whatsapp_ready, monkeypatch
):
    from app.services.chat_service import ChatService

    service = ChatService(db_session)
    service.save_incoming(test_user.tenant_id, "+919000000123", "hello", message_id=f"wamid.{uuid.uuid4().hex}")

    # Each real send gets its own provider id; a stub returning one id twice
    # would collide on the message table and test the wrong thing.
    provider = AsyncMock(
        side_effect=[
            {"messages": [{"id": f"wamid.out.{uuid.uuid4().hex}"}]},
            {"messages": [{"id": f"wamid.out.{uuid.uuid4().hex}"}]},
        ]
    )
    monkeypatch.setattr("app.api.whatsapp.whatsapp_client.send_text_message", provider)

    assert (await _send_text(client, auth_headers)).status_code == 200
    assert (await _send_text(client, auth_headers)).status_code == 200
    assert provider.await_count == 2
