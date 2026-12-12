# tests/integration/test_send_throttle.py
"""
One account cannot flood one customer.

The limits elsewhere in this product are per workspace, because they protect the
bill or the platform. This one is per conversation, because the damage is to the
person holding the phone: a loop, a stuck worker or an impatient hand should not
send forty messages to one customer in a minute, and Meta's spam signals would
punish the workspace's own number for it.

The counter is driven through the real route with only the provider call faked,
so a throttle wired in the wrong place - after the send, or on the wrong key -
fails here rather than showing up as a customer who got the same message twice.
"""

from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient

from app.integrations.whatsapp_client import whatsapp_client
from app.services import send_throttle

pytestmark = pytest.mark.asyncio

PHONE = "+919444285541"


class FakeRedis:
    """Just the counter command the throttle uses."""

    def __init__(self):
        self.store: dict[str, int] = {}

    def incr(self, key):
        self.store[key] = self.store.get(key, 0) + 1
        return self.store[key]

    def expire(self, key, seconds):
        return True


@pytest.fixture
def counter(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr("app.core.cache._sync_client", client)
    return client


@pytest.fixture
def limit(monkeypatch):
    def _set(value: int):
        from app.core.config import settings

        monkeypatch.setattr(settings, "WHATSAPP_PER_CONTACT_PER_MINUTE", value)

    return _set


@pytest.fixture
def ready_to_send(test_workspace, db_session, monkeypatch):
    """
    A workspace with WhatsApp credentials, a consented customer and an open
    window: everything the send route needs, so the throttle is what is left.
    """
    from app.models.auth import User
    from app.models.crm import Contact
    from app.services.chat_service import ChatService
    from app.services.consent_service import ConsentService

    tenant, _roles = test_workspace
    tenant.wa_phone_number_id = "1234567890"
    tenant.wa_access_token = "test-token"
    db_session.add(tenant)
    db_session.commit()

    owner = db_session.query(User).filter(User.tenant_id == tenant.id).first()
    contact = Contact(tenant_id=tenant.id, name="Flooded Customer", phone=PHONE, owner_id=owner.id)
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    ConsentService(db_session).record(
        tenant.id, contact.id, "whatsapp", "service", "granted", basis="implied_transaction"
    )
    ChatService(db_session).save_incoming(tenant.id, PHONE, "Please send the details.")

    # A fresh id per call: Meta issues one per message, and the stored record
    # keys on it, so a fake that repeats itself fails on the second send for a
    # reason that has nothing to do with the throttle.
    sent: list[str] = []

    def _fake(*args, **kwargs):
        sent.append(f"wamid.FLOOD{len(sent)}")
        return {"messages": [{"id": sent[-1]}]}

    send = AsyncMock(side_effect=_fake)
    monkeypatch.setattr(whatsapp_client, "send_text_message", send)
    return tenant, send


async def _send(client: AsyncClient, headers) -> int:
    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": PHONE, "message": "Your order is on the way.", "purpose": "service"},
        headers=headers,
    )
    return res.status_code


async def test_a_flood_of_sends_to_one_number_is_stopped(
    client: AsyncClient, auth_headers, ready_to_send, counter, limit
):
    limit(3)

    statuses = [await _send(client, auth_headers) for _ in range(4)]

    assert statuses[:3] == [200, 200, 200], statuses
    assert statuses[3] == 429, statuses


async def test_the_refusal_says_when_it_lifts(
    client: AsyncClient, auth_headers, ready_to_send, counter, limit
):
    limit(1)
    await _send(client, auth_headers)

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": PHONE, "message": "Again.", "purpose": "service"},
        headers=auth_headers,
    )

    assert res.status_code == 429
    assert "in the last minute" in res.json()["detail"]
    assert res.headers.get("Retry-After")


async def test_the_throttled_message_never_reaches_the_provider(
    client: AsyncClient, auth_headers, ready_to_send, counter, limit
):
    _tenant, send = ready_to_send
    limit(1)

    await _send(client, auth_headers)
    blocked = await _send(client, auth_headers)

    assert blocked == 429
    assert send.await_count == 1, "the provider was called for a message that was refused"


async def test_a_second_customer_has_their_own_budget(
    client: AsyncClient, auth_headers, ready_to_send, db_session, counter, limit
):
    """
    The budget belongs to the conversation, not to the account.

    An account that has messaged one customer too often can still answer the
    next one, which is the difference between a throttle and a lockout.
    """
    from app.models.auth import User
    from app.models.crm import Contact
    from app.services.chat_service import ChatService
    from app.services.consent_service import ConsentService

    tenant, _provider = ready_to_send
    limit(1)
    await _send(client, auth_headers)
    assert await _send(client, auth_headers) == 429

    other_number = "+919444285542"
    owner = db_session.query(User).filter(User.tenant_id == tenant.id).first()
    other = Contact(tenant_id=tenant.id, name="Second Customer", phone=other_number, owner_id=owner.id)
    db_session.add(other)
    db_session.commit()
    db_session.refresh(other)
    ConsentService(db_session).record(
        tenant.id, other.id, "whatsapp", "service", "granted", basis="implied_transaction"
    )
    ChatService(db_session).save_incoming(tenant.id, other_number, "And for me?")

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": other_number, "message": "Here you go.", "purpose": "service"},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text


async def test_a_limit_of_zero_disables_the_throttle(
    client: AsyncClient, auth_headers, ready_to_send, counter, limit
):
    limit(0)

    for _ in range(4):
        assert await _send(client, auth_headers) == 200


async def test_a_missing_counter_allows_the_send(
    client: AsyncClient, auth_headers, ready_to_send, limit, monkeypatch
):
    limit(1)
    monkeypatch.setattr(send_throttle, "increment_counter_sync", lambda key, ttl: None)

    for _ in range(2):
        assert await _send(client, auth_headers) == 200


def test_the_same_number_is_one_budget_however_it_is_written():
    from datetime import datetime, timezone

    at = datetime(2026, 12, 12, 23, 30, tzinfo=timezone.utc)
    spaced = send_throttle.window_key(1, "+91 94442 85541", at)
    plain = send_throttle.window_key(1, "+919444285541", at)
    assert spaced == plain
    assert send_throttle.window_key(2, "+919444285541", at) != plain
