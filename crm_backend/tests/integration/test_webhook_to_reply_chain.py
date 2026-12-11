# tests/integration/test_webhook_to_reply_chain.py
"""
One message, end to end: signed webhook in, message stored, reply out.

Each hop of this chain has its own test. Nothing drove them in order, so a
break between two hops that both pass - a webhook that stores the message under
a conversation the reply route cannot find, say - would have shipped quietly.
A manual script used to walk this by hand; this is that walk, as a test.

The AI provider is faked here on purpose. What is being tested is the wiring,
not the model: the reply route has to find the conversation the webhook created
and produce suggestions for the message the webhook stored.
"""

from types import SimpleNamespace

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.models.chat import ChatMessage, Conversation
from app.models.extensions import ReplySuggestion
from app.models.tenant import Tenant

pytestmark = pytest.mark.asyncio


def _fake_client(reply_text: str):
    """Stands in for the OpenAI client the reply service builds."""

    class _Completions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=reply_text))]
            )

    return SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))


async def test_a_webhook_message_becomes_a_reply_suggestion(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    from app.services.embedding_service import EmbeddingService

    # The provider is faked, so the key only has to exist: the route answers 503
    # when it does not, and that path has its own test.
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-dummy-key")
    monkeypatch.setattr(
        "app.services.reply_service.build_client",
        lambda: _fake_client(
            "Yes, it ships Tuesday.\nWe can hold one for you.\nWant me to check stock?"
        ),
    )

    # RAG retrieval would reach the network. It is not what this test is about,
    # and the service already treats a failed lookup as "no past cases".
    monkeypatch.setattr(EmbeddingService, "embed_text", lambda self, text, tenant_id=None: [0.0] * 8)
    monkeypatch.setattr(EmbeddingService, "search_similar", lambda self, tenant_id, vec, limit=2: [])

    # A workspace that owns the number the payload arrives on.
    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    phone_number_id = "PNIDCHAIN0001"
    tenant.wa_phone_number_id = phone_number_id
    db_session.commit()

    import hashlib
    import hmac
    import json

    customer = "+15550007777"
    wamid = "wamid.chain.1"
    payload = {
        "object": "whatsapp_business_account",
        "entry": [{
            "id": "123456789",
            "changes": [{
                "field": "messages",
                "value": {
                    "messaging_product": "whatsapp",
                    "metadata": {
                        "display_phone_number": phone_number_id,
                        "phone_number_id": phone_number_id,
                    },
                    "contacts": [{"profile": {"name": "Chain"}, "wa_id": customer}],
                    "messages": [{
                        "from": customer,
                        "id": wamid,
                        "timestamp": "1600000000",
                        "type": "text",
                        "text": {"body": "Does the walnut shelf ship this week?"},
                    }],
                },
            }],
        }],
    }

    body = json.dumps(payload).encode("utf-8")
    signature = hmac.new(
        settings.WHATSAPP_APP_SECRET.encode(), body, hashlib.sha256
    ).hexdigest()

    # 1. In
    res = await client.post(
        "/v1/api/webhooks/whatsapp",
        content=body,
        headers={
            "X-Hub-Signature-256": f"sha256={signature}",
            "Content-Type": "application/json",
        },
    )
    assert res.status_code == 200, res.text

    # 2. Stored, under this workspace, findable by the number the customer wrote from
    db_session.expire_all()
    conversation = (
        db_session.query(Conversation)
        .filter(
            Conversation.tenant_id == me.tenant_id,
            Conversation.customer_number == customer,
        )
        .first()
    )
    assert conversation is not None, "The webhook answered 200 but stored no conversation"

    message = (
        db_session.query(ChatMessage)
        .filter(
            ChatMessage.tenant_id == me.tenant_id,
            ChatMessage.message_id == wamid,
        )
        .first()
    )
    assert message is not None, "The webhook answered 200 but stored no message"
    assert message.text == "Does the walnut shelf ship this week?"
    assert message.conversation_id == conversation.id

    # 3. Out: the reply route finds that conversation and produces suggestions
    res = await client.post(
        f"/v1/api/ai/replies/{conversation.id}", headers=headers_for(me)
    )
    assert res.status_code == 200, res.text

    suggestions = res.json()
    assert len(suggestions) == 3, f"Expected three suggestions, got {suggestions}"
    assert [s["rank"] for s in suggestions] == [1, 2, 3]
    assert suggestions[0]["suggestion"] == "Yes, it ships Tuesday."

    # And they were stored against the message the webhook created, not a stray one.
    db_session.expire_all()
    stored = (
        db_session.query(ReplySuggestion)
        .filter(ReplySuggestion.message_id == message.id)
        .order_by(ReplySuggestion.rank)
        .all()
    )
    assert [s.suggestion for s in stored] == [s["suggestion"] for s in suggestions]
