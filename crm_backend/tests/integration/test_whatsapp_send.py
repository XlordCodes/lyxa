# tests/integration/test_whatsapp_send.py
"""
The Inbox reply box: does the message actually leave, and does the thread show it?

Meta is not reachable from a test, so the client's network call is replaced and
everything on this side of it runs for real: the credential lookup, the stored
message, the conversation timestamp, the id the provider handed back.
"""
import pytest
from unittest.mock import AsyncMock

from app.integrations.whatsapp_client import whatsapp_client

pytestmark = pytest.mark.asyncio


async def test_status_is_false_and_says_why_without_credentials(client, auth_headers):
    res = await client.get("/v1/api/whatsapp/status", headers=auth_headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["configured"] is False
    assert "WhatsApp credentials" in body["reason"]


async def test_send_text_stores_the_message_and_returns_the_provider_id(
    client, auth_headers, test_workspace, db_session, monkeypatch
):
    tenant, _roles = test_workspace
    tenant.wa_phone_number_id = "1234567890"
    tenant.wa_access_token = "test-token"
    db_session.add(tenant)
    db_session.commit()

    # A customer who agreed to service messages: the send is what this test is
    # about, and consent is enforced before it.
    from app.models.crm import Contact
    from app.services.consent_service import ConsentService

    from app.models.auth import User

    owner = db_session.query(User).filter(User.tenant_id == tenant.id).first()
    contact = Contact(
        tenant_id=tenant.id,
        name="Reply Customer",
        phone="+919444285541",
        owner_id=owner.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    ConsentService(db_session).record(
        tenant.id, contact.id, "whatsapp", "service", "granted", basis="implied_transaction"
    )

    # They wrote in first, which is what opens WhatsApp's 24-hour window. A
    # free-form reply outside it is refused before this point.
    from app.services.chat_service import ChatService

    ChatService(db_session).save_incoming(
        tenant.id, "+919444285541", "Is the flat still available?"
    )

    send = AsyncMock(return_value={"messages": [{"id": "wamid.TEST123"}]})
    monkeypatch.setattr(whatsapp_client, "send_text_message", send)

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+919444285541", "message": "Yes, it is still available."},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "sent"
    assert send.await_count == 1
    assert send.await_args.kwargs["to_phone"] == "+919444285541"
    assert send.await_args.kwargs["phone_number_id"] == "1234567890"

    convos = await client.get("/v1/api/chat/conversations", headers=auth_headers)
    assert convos.status_code == 200
    convo_id = next(
        c["id"] for c in convos.json() if c["customer_number"] == "+919444285541"
    )

    thread = await client.get(
        f"/v1/api/chat/conversations/{convo_id}", headers=auth_headers
    )
    assert thread.status_code == 200
    # The route answers a page now: the messages plus the cursor for the one
    # before them, so a thread longer than fifty can be read backwards.
    rows = thread.json()["items"]
    sent = next(m for m in rows if m["text"] == "Yes, it is still available.")
    assert sent["from_number"] == "system"
    assert sent["message_id"] == "wamid.TEST123"
