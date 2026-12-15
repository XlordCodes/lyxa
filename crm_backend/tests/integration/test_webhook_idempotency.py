# tests/integration/test_webhook_idempotency.py
"""
A webhook delivery that Meta retries must not create a second message or run
the AI pipeline twice.
"""

import hashlib
import hmac
import json
import time
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import ChatMessage
from app.models.tenant import Tenant
from app.services.chat_service import ChatService

pytestmark = pytest.mark.asyncio


def _delivery(from_number: str, wamid: str) -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [{
            "id": "123456789",
            "changes": [{
                "value": {
                    "messaging_product": "whatsapp",
                    "metadata": {
                        "display_phone_number": "1234567890",
                        "phone_number_id": "1234567890",
                    },
                    "messages": [{
                        "from": from_number,
                        "id": wamid,
                        "timestamp": str(int(time.time())),
                        "type": "text",
                        "text": {"body": "I want to buy a cake"},
                    }],
                },
                "field": "messages",
            }],
        }],
    }


def _signed(payload: dict):
    body = json.dumps(payload).encode("utf-8")
    signature = hmac.new(
        settings.WHATSAPP_APP_SECRET.encode(), body, hashlib.sha256
    ).hexdigest()
    return body, {
        "X-Hub-Signature-256": f"sha256={signature}",
        "Content-Type": "application/json",
    }


async def test_replaying_the_same_delivery_creates_one_message(
    client: AsyncClient, db_session: Session, auth_headers: dict
):
    tenant = db_session.query(Tenant).filter(Tenant.id == 1).first()
    if tenant is None:
        tenant = Tenant(id=1, name="Webhook Idempotency Workspace")
        db_session.add(tenant)
    tenant.wa_phone_number_id = "1234567890"
    db_session.commit()

    wamid = f"wamid.{uuid.uuid4().hex}"
    body, headers = _signed(_delivery(f"91{uuid.uuid4().int}"[:12], wamid))

    first = await client.post("/v1/api/webhooks/whatsapp", content=body, headers=headers)
    second = await client.post("/v1/api/webhooks/whatsapp", content=body, headers=headers)

    # A retry is acknowledged, not rejected: Meta keeps retrying on a non-200.
    assert first.status_code == 200
    assert second.status_code == 200

    stored = db_session.query(ChatMessage).filter(ChatMessage.message_id == wamid).all()
    assert len(stored) == 1, f"Expected one message for {wamid}, found {len(stored)}"


def test_save_incoming_is_idempotent_and_skips_the_ai_task(db_session, mock_celery_tasks):
    service = ChatService(db_session)
    wamid = f"wamid.{uuid.uuid4().hex}"

    first = service.save_incoming(1, "+919999000011", "hello", message_id=wamid)
    second = service.save_incoming(1, "+919999000011", "hello", message_id=wamid)

    assert second.id == first.id
    assert db_session.query(ChatMessage).filter(ChatMessage.message_id == wamid).count() == 1

    # The AI pipeline runs once, not once per delivery.
    assert mock_celery_tasks["ai"].call_count == 1


def test_two_different_messages_are_both_kept(db_session):
    service = ChatService(db_session)

    first = service.save_incoming(1, "+919999000012", "first", message_id=f"wamid.{uuid.uuid4().hex}")
    second = service.save_incoming(1, "+919999000012", "second", message_id=f"wamid.{uuid.uuid4().hex}")

    assert first.id != second.id


async def test_five_copies_of_one_delivery_arriving_together_create_one_message(
    client: AsyncClient, db_session: Session, mock_celery_tasks
):
    """
    The checklist case: replay one captured payload five times concurrently.

    Sequential retries were already covered. Concurrent ones are the harder
    case, because every copy can pass the "have I seen this?" check before any
    of them writes. The unique index on message_id is the real guard, and a
    caller that loses the race has to be answered, not raised at: Meta reads a
    500 as "try again", and it would keep trying.
    """
    import asyncio

    tenant = db_session.query(Tenant).filter(Tenant.id == 1).first()
    if tenant is None:
        tenant = Tenant(id=1, name="Webhook Idempotency Workspace")
        db_session.add(tenant)
    tenant.wa_phone_number_id = "1234567890"
    db_session.commit()

    wamid = f"wamid.{uuid.uuid4().hex}"
    from_number = f"91{uuid.uuid4().int}"[:12]
    body, headers = _signed(_delivery(from_number, wamid))

    responses = await asyncio.gather(
        *[
            client.post("/v1/api/webhooks/whatsapp", content=body, headers=headers)
            for _ in range(5)
        ]
    )

    assert [r.status_code for r in responses] == [200] * 5, [r.text for r in responses]

    db_session.expire_all()
    stored = db_session.query(ChatMessage).filter(ChatMessage.message_id == wamid).all()
    assert len(stored) == 1, f"five copies produced {len(stored)} messages"

    # One side effect: the AI pipeline is queued for the message that was kept,
    # not once per delivery.
    assert mock_celery_tasks["ai"].call_count == 1


async def test_a_sender_over_the_ceiling_creates_nothing(
    client: AsyncClient, db_session: Session, monkeypatch
):
    """
    Past the ceiling a message is not stored, no contact is created and nobody
    is notified. Meta still gets its 200: a retry would only repeat the refusal.
    """
    from app.services import inbound_limit

    tenant = db_session.query(Tenant).filter(Tenant.id == 1).first()
    if tenant is None:
        tenant = Tenant(id=1, name="Webhook Ceiling Workspace")
        db_session.add(tenant)
    tenant.wa_phone_number_id = "1234567890"
    db_session.commit()

    async def refuse(tenant_id: int, sender: str, **kwargs) -> bool:
        return False

    monkeypatch.setattr(inbound_limit, "allow", refuse)

    wamid = f"wamid.{uuid.uuid4().hex}"
    body, headers = _signed(_delivery(f"91{uuid.uuid4().int}"[:12], wamid))
    response = await client.post("/v1/api/webhooks/whatsapp", content=body, headers=headers)

    assert response.status_code == 200
    stored = db_session.query(ChatMessage).filter(ChatMessage.message_id == wamid).all()
    assert stored == []


async def test_the_ceiling_is_wired_into_the_webhook(
    client: AsyncClient, db_session: Session, monkeypatch
):
    """
    The ceiling, driven through the route rather than patched out of it.

    The test above stubs inbound_limit.allow and asserts what the route does when
    it is told no - which is a branch, not the wiring. Deleting the call from the
    webhook left every test in the file green, so nothing was watching the thing
    that matters: a sender over the quota really does stop being stored.

    This sets the quota to one and sends two messages from one number through the
    signed route. The first is kept, the second is not, and Meta is answered 200
    for both because a retry would only repeat the refusal.
    """
    from app.core.config import settings as app_settings

    tenant = db_session.query(Tenant).filter(Tenant.id == 1).first()
    if tenant is None:
        tenant = Tenant(id=1, name="Webhook Ceiling Workspace")
        db_session.add(tenant)
    tenant.wa_phone_number_id = "1234567890"
    db_session.commit()

    monkeypatch.setattr(app_settings, "INBOUND_HOURLY_QUOTA", 1)

    sender = f"91{uuid.uuid4().int}"[:12]
    first_wamid = f"wamid.{uuid.uuid4().hex}"
    second_wamid = f"wamid.{uuid.uuid4().hex}"

    first_body, first_headers = _signed(_delivery(sender, first_wamid))
    second_body, second_headers = _signed(_delivery(sender, second_wamid))

    first = await client.post("/v1/api/webhooks/whatsapp", content=first_body, headers=first_headers)
    second = await client.post("/v1/api/webhooks/whatsapp", content=second_body, headers=second_headers)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text

    db_session.expire_all()
    kept = (
        db_session.query(ChatMessage)
        .filter(ChatMessage.message_id.in_([first_wamid, second_wamid]))
        .all()
    )
    assert [message.message_id for message in kept] == [first_wamid], (
        "the first message is kept and the one past the ceiling is not; "
        f"stored instead: {[message.message_id for message in kept]}"
    )
