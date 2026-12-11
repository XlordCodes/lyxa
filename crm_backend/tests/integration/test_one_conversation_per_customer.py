# tests/integration/test_one_conversation_per_customer.py
"""
One customer, one conversation.

The thread used to be split whenever more than 30 minutes passed between two
messages, so a customer who replied the next morning appeared as a stranger
with no history, and the assistant lost the context it had built. The user's
words: "he takes irregular gaps and does not want his threads split."
"""

from datetime import datetime, timedelta, timezone

import hashlib
import hmac
import json

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.models.chat import ChatMessage, Conversation
from app.models.tenant import Tenant

pytestmark = pytest.mark.asyncio


def _payload(phone_number_id: str, customer: str, wamid: str, text: str) -> bytes:
    return json.dumps({
        "object": "whatsapp_business_account",
        "entry": [{
            "id": "123456789",
            "changes": [{
                "field": "messages",
                "value": {
                    "messaging_product": "whatsapp",
                    "metadata": {"phone_number_id": phone_number_id},
                    "messages": [{
                        "from": customer,
                        "id": wamid,
                        "timestamp": "1600000000",
                        "type": "text",
                        "text": {"body": text},
                    }],
                },
            }],
        }],
    }).encode("utf-8")


def _headers(body: bytes) -> dict:
    signature = hmac.new(
        settings.WHATSAPP_APP_SECRET.encode(), body, hashlib.sha256
    ).hexdigest()
    return {
        "X-Hub-Signature-256": f"sha256={signature}",
        "Content-Type": "application/json",
    }


async def test_a_reply_three_hours_later_lands_in_the_same_thread(
    client: AsyncClient, db_session, make_workspace_user
):
    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    phone_number_id = "PNIDONECONVO1"
    tenant.wa_phone_number_id = phone_number_id
    db_session.commit()

    customer = "+15550008888"

    body = _payload(phone_number_id, customer, "wamid.gap.1", "do you ship to Pune?")
    first = await client.post("/v1/api/webhooks/whatsapp", content=body, headers=_headers(body))
    assert first.status_code == 200, first.text

    db_session.expire_all()
    convo = (
        db_session.query(Conversation)
        .filter(Conversation.tenant_id == me.tenant_id, Conversation.customer_number == customer)
        .one()
    )

    # Three hours pass before the customer replies. This used to be enough to
    # open a second thread.
    convo.last_message_at = datetime.now(timezone.utc) - timedelta(hours=3)
    db_session.commit()

    body = _payload(phone_number_id, customer, "wamid.gap.2", "and to Chennai?")
    second = await client.post("/v1/api/webhooks/whatsapp", content=body, headers=_headers(body))
    assert second.status_code == 200, second.text

    db_session.expire_all()
    threads = (
        db_session.query(Conversation)
        .filter(Conversation.tenant_id == me.tenant_id, Conversation.customer_number == customer)
        .all()
    )
    assert len(threads) == 1, (
        f"One customer was split across {len(threads)} conversations: "
        f"{[(t.id, t.last_message_at) for t in threads]}"
    )

    messages = (
        db_session.query(ChatMessage)
        .filter(ChatMessage.tenant_id == me.tenant_id, ChatMessage.message_id.in_(["wamid.gap.1", "wamid.gap.2"]))
        .all()
    )
    assert len(messages) == 2
    assert {m.conversation_id for m in messages} == {convo.id}, (
        "The second message did not land in the thread the first one opened"
    )
