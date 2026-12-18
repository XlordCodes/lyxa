# tests/integration/test_conversations.py
import pytest
import uuid
import hmac
import hashlib
import json
import time
from httpx import AsyncClient
from app.core.config import settings

# Mark all tests in this module as asyncio
pytestmark = pytest.mark.asyncio

# -----------------------------------------------------------------------------
# TESTS
# -----------------------------------------------------------------------------

async def test_get_conversations_empty_initially(client: AsyncClient, auth_headers):
    """
    Verify that a new user sees an empty conversation list initially.
    """
    res = await client.get("/v1/api/chat/conversations", headers=auth_headers)
    assert res.status_code == 200, f"Failed to list conversations: {res.text}"
    assert res.json() == []

async def test_create_and_list_message(client: AsyncClient, auth_headers):
    """
    1. Create a Message via the Messages API.
    2. Retrieve it via the Messages API to confirm persistence.
    """
    # 1. Create a Message
    payload = {
        "message_type": "text",
        "from_number": "+919988776655",
        "text": "Hello, is this available?"
    }
    
    # Path: /v1/api/messages
    res = await client.post("/v1/api/messages", json=payload, headers=auth_headers)
    assert res.status_code == 201, f"Message creation failed: {res.text}"
    msg_id = res.json()["id"]

    # 2. List Messages to confirm it appears
    # Note: Use 'params' dict so httpx encodes the '+' symbol correctly (%2B)
    list_res = await client.get(
        "/v1/api/messages", 
        params={"from_number": payload['from_number']}, 
        headers=auth_headers
    )
    assert list_res.status_code == 200
    
    messages = list_res.json()
    assert len(messages) >= 1
    assert messages[0]["text"] == payload["text"]
    assert messages[0]["id"] == msg_id

async def test_webhook_flow_creates_conversation(client: AsyncClient, auth_headers, db_session, test_user):
    """
    Integration: 
    1. Simulate an incoming WhatsApp Webhook.
    2. Verify data via the Chat API.
    """
    # 0. The webhook routes by phone_number_id, so the tenant has to be linked
    # to the one the payload carries, or the message is ignored as unlinked.
    from app.models.tenant import Tenant
    # The caller's own workspace: the token and the webhook must land on the
    # same tenant for the conversation to show up in this user's list.
    tenant = db_session.query(Tenant).filter(Tenant.id == test_user.tenant_id).first()
    tenant.wa_phone_number_id = "1234567890"
    db_session.commit()

    # 1. Simulate Webhook
    customer_number = f"91{uuid.uuid4().int}"[:12]
    
    webhook_payload = {
        "object": "whatsapp_business_account",
        "entry": [{
            "id": "123456789",
            "changes": [{
                "value": {
                    "messaging_product": "whatsapp",
                    "metadata": {
                        "display_phone_number": "1234567890",
                        "phone_number_id": "1234567890" },
                    "messages": [{
                        "from": customer_number,
                        "id": f"wamid.{uuid.uuid4().hex}",
                        "timestamp": str(int(time.time())),
                        "type": "text",
                        "text": {"body": "I want to buy a cake"} 
                        }]
                    },
                "field": "messages" 
                }] 
            }] 
        }
    
    # Sign request (HMAC-SHA256)
    payload_bytes = json.dumps(webhook_payload).encode("utf-8")
    secret = settings.WHATSAPP_APP_SECRET.encode() 
    signature = hmac.new(secret, payload_bytes, hashlib.sha256).hexdigest()
    
    headers = { 
               "X-Hub-Signature-256": f"sha256={signature}",
               "Content-Type": "application/json" 
               }

    # Send Webhook
    res = await client.post("/v1/api/webhooks/whatsapp", content=payload_bytes, headers=headers)
    assert res.status_code == 200

    # 2. Verify Conversation Created
    # Assuming chat_service creates a conversation accessible via this endpoint
    chat_res = await client.get("/v1/api/chat/conversations", headers=auth_headers)
    assert chat_res.status_code == 200
    
    conversations = chat_res.json()
    # The webhook's sender is bare digits and the stored number is normalised to
    # E.164, so compare on the normalised form rather than the raw payload.
    from app.core.phones import normalise_phone

    my_convo = next(
        (c for c in conversations if c.get("customer_number") == normalise_phone(customer_number)),
        None,
    )
    
    assert my_convo is not None, "Webhook did not create a conversation!"
    
    # 3. Verify Message Content
    msg_res = await client.get(f"/v1/api/chat/conversations/{my_convo['id']}", headers=auth_headers)
    assert msg_res.status_code == 200
    
    # The route answers a page: the messages plus the cursor for the one before
    # them, because a thread longer than fifty used to stop without saying so.
    messages = msg_res.json()["items"]
    assert len(messages) > 0
    assert any(m["text"] == "I want to buy a cake" for m in messages)

async def test_the_same_number_in_two_shapes_is_one_thread(
    client: AsyncClient, auth_headers, db_session, test_user
):
    """
    WhatsApp sends bare digits; the app sends E.164. Both are one person, and
    they used to land in two conversations, each with half the history.
    """
    from app.models.tenant import Tenant

    tenant = db_session.query(Tenant).filter(Tenant.id == test_user.tenant_id).first()
    tenant.wa_phone_number_id = "9876543210"
    db_session.commit()

    # A real shape: an Indian mobile is +91 and ten digits starting 6-9. The
    # old fixture cut a uuid down to twelve characters, which produced numbers
    # (and landlines) the door now refuses - nothing could have matched them.
    digits = f"9198{uuid.uuid4().int % 10**8:08d}"
    with_plus = f"+{digits}"

    # 1. Inbound, the way the webhook delivers it: no plus.
    webhook_payload = {
        "object": "whatsapp_business_account",
        "entry": [{
            "id": "987654321",
            "changes": [{
                "value": {
                    "messaging_product": "whatsapp",
                    "metadata": {"display_phone_number": "9876543210", "phone_number_id": "9876543210"},
                    "messages": [{
                        "from": digits,
                        "id": f"wamid.{uuid.uuid4().hex}",
                        "timestamp": str(int(time.time())),
                        "type": "text",
                        "text": {"body": "inbound half of the story"},
                    }],
                },
                "field": "messages",
            }],
        }],
    }
    body = json.dumps(webhook_payload).encode("utf-8")
    signature = hmac.new(settings.WHATSAPP_APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    res = await client.post(
        "/v1/api/webhooks/whatsapp",
        content=body,
        headers={"X-Hub-Signature-256": f"sha256={signature}", "Content-Type": "application/json"},
    )
    assert res.status_code == 200, res.text

    # 2. The agent's side of it, the way the app sends it: with a plus.
    res = await client.post(
        "/v1/api/messages",
        json={"message_type": "text", "from_number": with_plus, "text": "outbound half"},
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text

    # 3. One conversation, holding both messages.
    convos = (await client.get("/v1/api/chat/conversations", headers=auth_headers)).json()
    matching = [c for c in convos if c["customer_number"] in (digits, with_plus)]
    assert len(matching) == 1, f"one number became {len(matching)} threads: {matching}"
    assert matching[0]["customer_number"] == with_plus

    detail = await client.get(f"/v1/api/chat/conversations/{matching[0]['id']}", headers=auth_headers)
    assert detail.status_code == 200, detail.text
    texts = {m["text"] for m in detail.json()["items"]}
    assert {"inbound half of the story", "outbound half"} <= texts
