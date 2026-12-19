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

    # A customer who wrote in: their message opens the 24-hour window, which is
    # the basis for the reply. No consent row is recorded here, because a reply
    # does not need one - that is what the window is for.
    from app.models.crm import Contact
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

    # A free-form reply outside the window is refused before this point.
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


async def test_a_2xx_with_no_message_id_is_not_reported_as_sent(
    client, auth_headers, test_workspace, db_session, monkeypatch
):
    """
    The provider answered, and confirmed nothing.

    The route read messages[0].id, and when the response carried no messages it
    still answered "sent" and wrote a row with message_id null - a message the
    product says it delivered on the strength of a response that never said so.
    """
    from app.models.auth import User
    from app.models.crm import Contact
    from app.services.chat_service import ChatService
    from app.integrations.whatsapp_client import whatsapp_client

    tenant, _roles = test_workspace
    tenant.wa_phone_number_id = "1234567890"
    tenant.wa_access_token = "test-token"
    db_session.add(tenant)
    db_session.commit()

    owner = db_session.query(User).filter(User.tenant_id == tenant.id).first()
    db_session.add(
        Contact(tenant_id=tenant.id, name="Quiet Provider", phone="+919444285542", owner_id=owner.id)
    )
    db_session.commit()
    ChatService(db_session).save_incoming(tenant.id, "+919444285542", "hello?")

    monkeypatch.setattr(
        whatsapp_client, "send_text_message", AsyncMock(return_value={"messages": []})
    )

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+919444285542", "message": "trying again"},
        headers=auth_headers,
    )

    assert res.status_code == 202, res.text
    assert res.json()["status"] == "unconfirmed"
    assert "cannot be called sent" in res.json()["message"]


async def test_a_number_that_is_not_on_whatsapp_is_refused_in_our_words(
    client, auth_headers, test_workspace, db_session, monkeypatch
):
    """
    Meta's sentence names neither the number nor what to do about it.

    "(#131026) Message undeliverable" was passed through as the answer. The
    sentence the person reads now names the number, says it is not on WhatsApp,
    and offers a different number or a call.
    """
    from app.models.auth import User
    from app.models.crm import Contact
    from app.services.chat_service import ChatService
    from app.integrations.whatsapp_client import WhatsAppAPIError, whatsapp_client

    tenant, _roles = test_workspace
    tenant.wa_phone_number_id = "1234567890"
    tenant.wa_access_token = "test-token"
    db_session.add(tenant)
    db_session.commit()

    owner = db_session.query(User).filter(User.tenant_id == tenant.id).first()
    db_session.add(
        Contact(tenant_id=tenant.id, name="Landline", phone="+918023456789", owner_id=owner.id)
    )
    db_session.commit()
    ChatService(db_session).save_incoming(tenant.id, "+918023456789", "hello?")

    async def refuse(**kwargs):
        raise WhatsAppAPIError("(#131026) Message undeliverable", code=131026, status_code=400)

    monkeypatch.setattr(whatsapp_client, "send_text_message", refuse)

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+918023456789", "message": "hello"},
        headers=auth_headers,
    )

    assert res.status_code == 400, res.text
    detail = res.json()["detail"]
    assert "+918023456789" in detail
    assert "not on WhatsApp" in detail
    assert "call them" in detail


async def test_an_accepted_send_records_that_the_number_is_on_whatsapp(
    client, auth_headers, test_workspace, db_session, monkeypatch
):
    """
    The class: a fact the product learned and did not write down.

    whatsapp_gate's own rule is that an accepted send proves the number is on
    WhatsApp, and only the inbound path wrote it. So a number somebody fixed kept
    the "not on WhatsApp" warning until the customer happened to write in - the
    warning being wrong about now because nobody told it about the send.
    """
    from app.models.auth import User
    from app.models.crm import Contact
    from app.services import whatsapp_gate
    from app.services.chat_service import ChatService
    from app.integrations.whatsapp_client import whatsapp_client

    tenant, _roles = test_workspace
    tenant.wa_phone_number_id = "1234567890"
    tenant.wa_access_token = "test-token"
    db_session.add(tenant)
    db_session.commit()

    owner = db_session.query(User).filter(User.tenant_id == tenant.id).first()
    contact = Contact(
        tenant_id=tenant.id, name="Fixed Number", phone="+918023456780", owner_id=owner.id
    )
    db_session.add(contact)
    db_session.commit()
    ChatService(db_session).save_incoming(tenant.id, "+918023456780", "my new number works?")
    # The inbound message above writes 'on' by design - that is the path this
    # test is not about. Put the warning back afterwards, or the test would pass
    # on the setup's write and prove nothing about the send.
    contact.whatsapp_state = whatsapp_gate.WHATSAPP_NOT_ON
    db_session.commit()

    async def accept(**kwargs):
        return {"messages": [{"id": "wamid.accepted.1"}]}

    monkeypatch.setattr(whatsapp_client, "send_text_message", accept)

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+918023456780", "message": "it does"},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text

    db_session.expire_all()
    after = db_session.query(Contact).filter(Contact.id == contact.id).one()
    assert after.whatsapp_state == whatsapp_gate.WHATSAPP_ON
    assert after.whatsapp_checked_at is not None


async def test_a_500_from_the_provider_says_the_message_may_have_gone(
    client, auth_headers, test_workspace, db_session, monkeypatch
):
    """
    The true sentence for an uncertain send, not the generic one.

    A provider 500 can arrive after the provider already accepted the message, so
    "something went wrong on our side, nothing you did caused it" is a lie about
    a message that may be on its way. The route's own sentence is allowed through
    the 500 body now.
    """
    from app.models.auth import User
    from app.models.crm import Contact
    from app.services.chat_service import ChatService
    from app.integrations.whatsapp_client import whatsapp_client

    tenant, _roles = test_workspace
    tenant.wa_phone_number_id = "1234567890"
    tenant.wa_access_token = "test-token"
    db_session.add(tenant)
    db_session.commit()

    owner = db_session.query(User).filter(User.tenant_id == tenant.id).first()
    db_session.add(
        Contact(tenant_id=tenant.id, name="Uncertain", phone="+919444285543", owner_id=owner.id)
    )
    db_session.commit()
    ChatService(db_session).save_incoming(tenant.id, "+919444285543", "hello?")

    async def boom(**kwargs):
        raise RuntimeError("connection reset after the request was written")

    monkeypatch.setattr(whatsapp_client, "send_text_message", boom)

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+919444285543", "message": "hello"},
        headers=auth_headers,
    )

    assert res.status_code == 500, res.text
    body = res.json()
    text = body.get("detail") or body.get("error", {}).get("message", "")
    assert "could not confirm the WhatsApp message was sent" in text, body
    assert "Nothing you did caused it" not in text


async def test_a_message_is_saved_even_when_the_broker_is_down(
    client, auth_headers, test_workspace, db_session, monkeypatch
):
    """
    The row is committed before the AI pass is queued, so a dead broker must not
    turn a saved message into "Nothing was changed".

    The old code let the enqueue failure escape: the handler answered 500 with a
    sentence saying nothing had changed, and the message was in the database.
    """
    from app.models.chat import ChatMessage
    from app.services import chat_service as chat_service_module

    tenant, _roles = test_workspace

    def broker_down(*args, **kwargs):
        raise RuntimeError("Error 111 connecting to localhost:6379")

    monkeypatch.setattr(chat_service_module.process_message_ai, "delay", broker_down)

    res = await client.post(
        "/v1/api/messages",
        json={"from_number": "+919444285544", "text": "the broker is down", "message_type": "text"},
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text

    stored = (
        db_session.query(ChatMessage)
        .filter(ChatMessage.tenant_id == tenant.id, ChatMessage.text == "the broker is down")
        .count()
    )
    assert stored == 1


async def test_a_retry_with_the_same_key_adds_no_second_message(
    client, auth_headers, test_workspace, db_session
):
    """A retried manual message with the same Idempotency-Key is one message."""
    from app.models.chat import ChatMessage

    tenant, _roles = test_workspace
    headers = dict(auth_headers)
    headers["Idempotency-Key"] = "manual-message-retry-1"

    body = {"from_number": "+919444285545", "text": "sent once", "message_type": "text"}
    first = await client.post("/v1/api/messages", json=body, headers=headers)
    second = await client.post("/v1/api/messages", json=body, headers=headers)

    assert first.status_code == 201, first.text
    assert second.status_code in (200, 201), second.text
    assert first.json()["id"] == second.json()["id"]

    stored = (
        db_session.query(ChatMessage)
        .filter(ChatMessage.tenant_id == tenant.id, ChatMessage.text == "sent once")
        .count()
    )
    assert stored == 1
