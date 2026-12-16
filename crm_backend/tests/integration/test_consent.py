# tests/integration/test_consent.py
"""
Consent: who agreed to what, on which channel, for which purpose.

What has to hold, because it decides whether a workspace may message someone at
all: a marketing send is refused without a recorded yes; the yes records where it
came from and when; a STOP on WhatsApp closes marketing on every channel; an
inbound message records its own basis and creates no contact; a reply inside the
24-hour window needs no opt-in at all; and a revocation is a new event, never an
overwrite, so the history survives.
"""

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.models.chat import ChatMessage, Conversation
from app.models.consent import ConsentEvent
from app.models.crm import Contact
from app.models.tenant import Tenant
from app.services.consent_service import ConsentService, is_stop_message

WORDING = "Yes, text me offers and updates on WhatsApp. Reply STOP to stop."


def _contact(db, user, name="Priya Sharma", phone=None):
    contact = Contact(
        tenant_id=user.tenant_id,
        name=name,
        phone=phone or f"+9194{uuid.uuid4().int % 10**8:08d}",
        owner_id=user.id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _signed(payload: dict):
    body = json.dumps(payload).encode("utf-8")
    signature = hmac.new(
        settings.WHATSAPP_APP_SECRET.encode(), body, hashlib.sha256
    ).hexdigest()
    return body, {
        "X-Hub-Signature-256": f"sha256={signature}",
        "Content-Type": "application/json",
    }


def _inbound(phone_number_id: str, number: str, text: str, wamid: str) -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [{
            "id": "123456789",
            "changes": [{
                "field": "messages",
                "value": {
                    "messaging_product": "whatsapp",
                    "metadata": {"phone_number_id": phone_number_id},
                    "messages": [{
                        "from": number,
                        "id": wamid,
                        "timestamp": "1600000000",
                        "type": "text",
                        "text": {"body": text},
                    }],
                },
            }],
        }],
    }


def test_a_marketing_send_needs_a_recorded_yes(db_session, make_workspace_user):
    me = make_workspace_user()
    contact = _contact(db_session, me)
    service = ConsentService(db_session)

    assert service.allows(me.tenant_id, contact.id, "whatsapp", "marketing") is False

    service.record(
        me.tenant_id, contact.id, "whatsapp", "marketing", "granted",
        basis="explicit", source="in_person", wording=WORDING, actor_id=me.id,
    )

    assert service.allows(me.tenant_id, contact.id, "whatsapp", "marketing") is True
    # A yes on one channel is not a yes on another.
    assert service.allows(me.tenant_id, contact.id, "email", "marketing") is False


def test_a_marketing_grant_without_a_source_is_refused(db_session, make_workspace_user):
    me = make_workspace_user()
    contact = _contact(db_session, me)

    # A yes with nothing saying where it came from is not evidence: the source
    # and the date are the whole record now.
    with pytest.raises(ValueError, match="where the yes came from"):
        ConsentService(db_session).record(
            me.tenant_id, contact.id, "whatsapp", "marketing", "granted", basis="explicit"
        )


def test_a_stop_on_one_channel_closes_marketing_on_every_channel(db_session, make_workspace_user):
    me = make_workspace_user()
    contact = _contact(db_session, me)
    service = ConsentService(db_session)

    for channel in ("whatsapp", "email", "sms"):
        service.record(
            me.tenant_id, contact.id, channel, "marketing", "granted",
            basis="explicit", source="in_person", wording=WORDING, actor_id=me.id,
        )

    written = service.revoke_everywhere(me.tenant_id, contact.id, note="sent STOP on WhatsApp")

    assert written == 3
    for channel in ("whatsapp", "email", "sms"):
        assert service.allows(me.tenant_id, contact.id, channel, "marketing") is False
    # The service purpose is untouched: the transaction still needs its notices.
    assert service.status(me.tenant_id, contact.id, "whatsapp", "service") == "none"


def test_the_history_is_kept_rather_than_overwritten(db_session, make_workspace_user):
    me = make_workspace_user()
    contact = _contact(db_session, me)
    service = ConsentService(db_session)

    service.record(me.tenant_id, contact.id, "whatsapp", "marketing", "granted",
                   basis="explicit", source="in_person", wording=WORDING, actor_id=me.id)
    service.record(me.tenant_id, contact.id, "whatsapp", "marketing", "revoked",
                   note="asked us to stop", actor_id=me.id)

    events = (
        db_session.query(ConsentEvent)
        .filter(ConsentEvent.contact_id == contact.id)
        .order_by(ConsentEvent.id)
        .all()
    )
    assert [e.action for e in events] == ["granted", "revoked"]
    assert events[0].wording == WORDING, "the words the person saw must survive the revocation"
    assert service.status(me.tenant_id, contact.id, "whatsapp", "marketing") == "revoked"


@pytest.mark.parametrize(
    "text",
    ["STOP", "stop", "Stop.", "unsubscribe", "OPT OUT", "cancel", "remove me"],
)
def test_stop_words_are_recognised(text):
    assert is_stop_message(text) is True


@pytest.mark.parametrize(
    "text",
    ["please stop sending me the newsletter", "stopping by tomorrow", "", None],
)
def test_ordinary_messages_are_not_stop_words(text):
    # "please stop sending me the newsletter" is a request a person should read,
    # not a keyword to act on silently.
    assert is_stop_message(text) is False


@pytest.mark.asyncio
async def test_the_webhook_records_a_basis_and_creates_no_contact(
    client: AsyncClient, db_session, make_workspace_user
):
    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    phone_number_id = "PNIDCONSENT01"
    tenant.wa_phone_number_id = phone_number_id
    db_session.commit()

    number = "+919400001234"
    body, headers = _signed(_inbound(phone_number_id, number, "do you deliver to Pune?", f"wamid.{uuid.uuid4().hex}"))
    res = await client.post("/v1/api/webhooks/whatsapp", content=body, headers=headers)
    assert res.status_code == 200, res.text

    db_session.expire_all()
    message = (
        db_session.query(ChatMessage)
        .filter(ChatMessage.tenant_id == me.tenant_id, ChatMessage.from_number == number)
        .first()
    )
    assert message is not None
    assert message.basis == "implied_inbound", "the first message must say why we may hold it"
    assert message.basis_at is not None

    assert (
        db_session.query(Contact).filter(Contact.tenant_id == me.tenant_id, Contact.phone == number).count() == 0
    ), "an inbound message must not create a contact; the business decides that"


@pytest.mark.asyncio
async def test_a_stop_from_a_known_customer_revokes_marketing(
    client: AsyncClient, db_session, make_workspace_user
):
    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    phone_number_id = "PNIDCONSENT02"
    tenant.wa_phone_number_id = phone_number_id
    db_session.commit()

    number = "+919400005678"
    contact = _contact(db_session, me, name="Stops Here", phone=number)
    service = ConsentService(db_session)
    service.record(me.tenant_id, contact.id, "whatsapp", "marketing", "granted",
                   basis="explicit", source="in_person", wording=WORDING, actor_id=me.id)

    body, headers = _signed(_inbound(phone_number_id, number, "STOP", f"wamid.{uuid.uuid4().hex}"))
    res = await client.post("/v1/api/webhooks/whatsapp", content=body, headers=headers)
    assert res.status_code == 200, res.text

    db_session.expire_all()
    assert service.allows(me.tenant_id, contact.id, "whatsapp", "marketing") is False
    assert service.allows(me.tenant_id, contact.id, "email", "marketing") is False


@pytest.mark.asyncio
async def test_a_whatsapp_send_is_refused_without_consent(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    # Configured, so the refusal can only be about consent.
    tenant = db_session.get(Tenant, me.tenant_id)
    tenant.wa_phone_number_id = "PNIDSEND0001"
    tenant.wa_access_token = "test-token"
    db_session.commit()

    contact = _contact(db_session, me, phone="+919400009999")
    # They wrote in, so the 24-hour window is open: the refusal that follows can
    # only be about consent, not about the window.
    from app.services.chat_service import ChatService

    ChatService(db_session).save_incoming(me.tenant_id, contact.phone, "Do you deliver to Salem?")

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": contact.phone, "message": "Big sale this week", "purpose": "marketing"},
        headers=headers_for(me),
    )

    assert res.status_code == 403, res.text
    assert "consent" in res.json()["detail"].lower(), res.text


@pytest.mark.asyncio
async def test_a_number_with_no_contact_cannot_be_sent_a_business_message(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    tenant.wa_phone_number_id = "PNIDSEND0002"
    tenant.wa_access_token = "test-token"
    db_session.commit()

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+919400007777", "message": "hello", "purpose": "service"},
        headers=headers_for(me),
    )

    # Nobody wrote in, so there is no window and no basis: the refusal is the
    # window's, and it says which. A marketing send to an unknown number is the
    # 403 below.
    assert res.status_code == 409, res.text
    assert "24 hours" in res.json()["detail"], res.text

    marketing = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+919400007777", "message": "hello", "purpose": "marketing"},
        headers=headers_for(me),
    )
    assert marketing.status_code == 403, marketing.text
    assert "no customer record" in marketing.json()["detail"].lower(), marketing.text


@pytest.mark.asyncio
async def test_consent_is_recorded_and_read_through_the_contact_routes(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    contact = _contact(db_session, me)

    before = await client.get(f"/v1/api/contacts/{contact.id}/consent", headers=headers_for(me))
    assert before.status_code == 200, before.text
    assert before.json()["whatsapp"]["marketing"]["status"] == "none"

    granted = await client.post(
        f"/v1/api/contacts/{contact.id}/consent",
        json={
            "channel": "whatsapp",
            "purpose": "marketing",
            "action": "granted",
            "source": "in_person",
        },
        headers=headers_for(me),
    )
    assert granted.status_code == 201, granted.text
    # One click and a date: the source is the evidence, and no sentence was typed.
    assert granted.json()["source"] == "in_person"
    assert granted.json()["wording"] is None

    after = await client.get(f"/v1/api/contacts/{contact.id}/consent", headers=headers_for(me))
    body = after.json()
    assert body["whatsapp"]["marketing"]["status"] == "granted"
    assert body["whatsapp"]["marketing"]["source"] == "in_person"
    assert body["email"]["marketing"]["status"] == "none"


@pytest.mark.asyncio
async def test_a_marketing_grant_through_the_api_needs_a_source(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    contact = _contact(db_session, me)

    res = await client.post(
        f"/v1/api/contacts/{contact.id}/consent",
        json={"channel": "whatsapp", "purpose": "marketing", "action": "granted"},
        headers=headers_for(me),
    )

    assert res.status_code == 400, res.text
    assert "where the yes came from" in res.json()["detail"].lower()


@pytest.mark.asyncio
async def test_consent_for_another_workspaces_contact_is_a_404(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    mine = make_workspace_user()
    theirs = make_workspace_user(name="Other")
    their_contact = _contact(db_session, theirs)

    res = await client.get(f"/v1/api/contacts/{their_contact.id}/consent", headers=headers_for(mine))
    assert res.status_code == 404, res.text


def test_a_bulk_job_skips_recipients_without_marketing_consent(
    db_session, make_workspace_user, monkeypatch
):
    """
    A campaign is marketing. Per recipient, not per job: one person's yes does
    not carry to the next person on the list.
    """
    from app.models.bulk import BulkJob, BulkMessage
    from app.services.bulk_service import BulkService

    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    tenant.wa_phone_number_id = "PNIDBULK0001"
    tenant.wa_access_token = "test-token"
    db_session.commit()

    yes = _contact(db_session, me, name="Said Yes", phone="+919400010001")
    no = _contact(db_session, me, name="Never Asked", phone="+919400010002")
    ConsentService(db_session).record(
        me.tenant_id, yes.id, "whatsapp", "marketing", "granted",
        basis="explicit", source="in_person", wording=WORDING, actor_id=me.id,
    )

    job = BulkJob(tenant_id=me.tenant_id, template_name="offer", language_code="en_US")
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)
    db_session.add_all([
        BulkMessage(job_id=job.id, tenant_id=job.tenant_id, to_number=yes.phone, status="pending"),
        BulkMessage(job_id=job.id, tenant_id=job.tenant_id, to_number=no.phone, status="pending"),
    ])
    db_session.commit()

    # The provider call is not what this test is about. It is patched through
    # monkeypatch, not assigned, so it is put back: a direct assignment here left
    # the fake in place and broke three later tests that do not expect it.
    import app.services.bulk_service as bulk_module

    sent_to = []

    def _send(**kwargs):
        sent_to.append(kwargs["to_number"])
        return {"messages": [{"id": "wamid.bulk"}]}

    monkeypatch.setattr(bulk_module.whatsapp_client, "send_template_sync", _send)

    BulkService(db_session).run_job(job.id)

    db_session.expire_all()
    assert yes.phone in sent_to, "a customer who said yes must still be messaged"
    assert no.phone not in sent_to, "a customer who never consented must not be messaged"

    skipped = (
        db_session.query(BulkMessage)
        .filter(BulkMessage.job_id == job.id, BulkMessage.to_number == no.phone)
        .one()
    )
    assert skipped.status == "skipped"
    assert "consent" in (skipped.last_error or "").lower()


# --- the batch answer -------------------------------------------------------
#
# A campaign asks "may I message this person" of every recipient. It used to ask
# one at a time, four or five queries each; the batch answer has to give exactly
# the same answers or a campaign sends to somebody it should not.


def _event(db, tenant, contact, channel, purpose, action, when, wording=WORDING, source="in_person"):
    from datetime import timedelta

    row = ConsentEvent(
        tenant_id=tenant.id,
        contact_id=contact.id,
        channel=channel,
        purpose=purpose,
        action=action,
        basis="explicit",
        source=source,
        wording=wording,
        created_at=when,
    )
    db.add(row)
    db.commit()
    return row


def test_the_batch_answer_matches_a_single_ask(db_session, make_workspace_user):
    from datetime import datetime, timedelta, timezone

    me = make_workspace_user()
    tenant = db_session.query(Tenant).filter(Tenant.id == me.tenant_id).one()
    base = datetime.now(timezone.utc) - timedelta(days=10)

    granted = _contact(db_session, me, name="Granted", phone="+919400020001")
    revoked = _contact(db_session, me, name="Revoked", phone="+919400020002")
    regranted = _contact(db_session, me, name="Regranted", phone="+919400020003")
    other_channel = _contact(db_session, me, name="Email only", phone="+919400020004")
    never = _contact(db_session, me, name="Never asked", phone="+919400020005")

    _event(db_session, tenant, granted, "whatsapp", "marketing", "granted", base)
    _event(db_session, tenant, revoked, "whatsapp", "marketing", "granted", base)
    _event(db_session, tenant, revoked, "whatsapp", "marketing", "revoked", base + timedelta(days=1))
    _event(db_session, tenant, regranted, "whatsapp", "marketing", "granted", base)
    _event(db_session, tenant, regranted, "whatsapp", "marketing", "revoked", base + timedelta(days=1))
    _event(db_session, tenant, regranted, "whatsapp", "marketing", "granted", base + timedelta(days=2))
    _event(db_session, tenant, other_channel, "email", "marketing", "granted", base)

    service = ConsentService(db_session)
    ids = [granted.id, revoked.id, regranted.id, other_channel.id, never.id, None]
    batch = service.decisions(me.tenant_id, ids, "whatsapp", "marketing")

    assert batch[granted.id] is True, "a yes is a yes"
    assert batch[revoked.id] is False, "a stop stays a stop"
    assert batch[regranted.id] is True, "a later yes reopens marketing"
    assert batch[other_channel.id] is False, "a yes on email is not a yes on WhatsApp"
    assert batch[never.id] is False, "no record is not consent"
    assert batch[None] is False, "a number with no contact behind it cannot consent"

    for contact_id in ids:
        assert service.allows(me.tenant_id, contact_id, "whatsapp", "marketing") == batch[contact_id]


def test_two_revocations_are_not_erased_by_one_regrant(db_session, make_workspace_user):
    """
    The row-by-row version read whichever revocation row came back first, so a
    person who stopped twice with a yes in between could be messaged. Any
    revocation without a later yes blocks now.
    """
    from datetime import datetime, timedelta, timezone

    me = make_workspace_user()
    tenant = db_session.query(Tenant).filter(Tenant.id == me.tenant_id).one()
    base = datetime.now(timezone.utc) - timedelta(days=10)
    contact = _contact(db_session, me, name="Stopped twice", phone="+919400020006")

    _event(db_session, tenant, contact, "whatsapp", "marketing", "revoked", base)
    _event(db_session, tenant, contact, "whatsapp", "marketing", "granted", base + timedelta(days=1))
    _event(db_session, tenant, contact, "whatsapp", "marketing", "revoked", base + timedelta(days=2))

    assert ConsentService(db_session).allows(
        me.tenant_id, contact.id, "whatsapp", "marketing"
    ) is False


def test_a_batch_asks_the_database_a_fixed_number_of_times(db_session, make_workspace_user, monkeypatch):
    """
    The point of the preload: the work must not grow with the number of
    recipients. Counted at the engine, so a query added inside the loop shows up.
    """
    from sqlalchemy import event

    from app.models.bulk import BulkJob, BulkMessage
    from app.services.bulk_service import BulkService

    me = make_workspace_user()
    tenant = db_session.query(Tenant).filter(Tenant.id == me.tenant_id).one()
    tenant.wa_access_token = "test-token"
    tenant.wa_phone_number_id = "123456789"
    db_session.commit()

    job = BulkJob(tenant_id=me.tenant_id, template_name="offer", language_code="en_US")
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    for i in range(50):
        contact = _contact(db_session, me, name=f"Person {i}", phone=f"+91940003{i:04d}")
        _event(db_session, tenant, contact, "whatsapp", "marketing", "granted", datetime.now(timezone.utc))
        db_session.add(
            BulkMessage(job_id=job.id, tenant_id=job.tenant_id, to_number=contact.phone, status="pending")
        )
    db_session.commit()

    import app.services.bulk_service as bulk_module

    monkeypatch.setattr(
        bulk_module.whatsapp_client, "send_template_sync", lambda **kwargs: {"messages": [{"id": "wamid"}]}
    )

    statements = []

    def _count(conn, cursor, statement, parameters, context, executemany):
        if statement.strip().upper().startswith("SELECT"):
            statements.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", _count)
    try:
        BulkService(db_session).run_job(job.id)
    finally:
        event.remove(engine, "before_cursor_execute", _count)

    assert len(statements) <= 15, (
        f"{len(statements)} selects for 50 recipients: the per-message queries are back"
    )


def test_a_marketing_stop_does_not_close_enquiry_or_service(db_session, make_workspace_user):
    """
    The other half of keeping the purposes apart.

    A marketing revocation closes marketing on every channel. It must not close
    the message a person asked for: an enquiry they sent us, or the service
    update about a job we are doing for them. Before this test, only the closing
    half was asserted.
    """
    me = make_workspace_user()
    tenant = db_session.query(Tenant).filter(Tenant.id == me.tenant_id).one()
    contact = _contact(db_session, me, name="Asked then stopped", phone="+919400030001")
    service = ConsentService(db_session)

    service.record(
        me.tenant_id, contact.id, "whatsapp", "enquiry", "granted",
        basis="explicit", wording="I asked about the price list.", actor_id=me.id,
    )
    service.record(
        me.tenant_id, contact.id, "whatsapp", "marketing", "granted",
        basis="explicit", source="in_person", wording=WORDING, actor_id=me.id,
    )
    service.record(
        me.tenant_id, contact.id, "whatsapp", "marketing", "revoked",
        basis="explicit", wording="Stop sending offers.", actor_id=me.id,
    )

    assert service.allows(me.tenant_id, contact.id, "whatsapp", "marketing") is False
    assert service.allows(me.tenant_id, contact.id, "whatsapp", "enquiry") is True, (
        "a stop on marketing closed the enquiry they asked for"
    )


@pytest.mark.asyncio
async def test_a_reply_inside_the_window_needs_no_consent_record(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    """
    The customer service window is the basis for a reply.

    WhatsApp allows a free-form answer to somebody who wrote in, for 24 hours,
    with no opt-in - their message is the permission. This workspace used to ask
    for a consent row anyway, which put a wall in the one flow that has to be
    fast: a customer asks a question and the reply box refuses until somebody
    records a yes they never gave.
    """
    from unittest.mock import AsyncMock

    from app.integrations.whatsapp_client import whatsapp_client
    from app.services.chat_service import ChatService

    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    tenant.wa_phone_number_id = "PNIDCONSENT03"
    tenant.wa_access_token = "test-token"
    db_session.commit()

    contact = _contact(db_session, me, name="Asks a question", phone="+919400008811")
    ChatService(db_session).save_incoming(me.tenant_id, contact.phone, "Is this still in stock?")

    # Nothing recorded for this contact, on any channel, for any purpose.
    assert ConsentService(db_session).status(me.tenant_id, contact.id, "whatsapp", "enquiry") == "none"

    send = AsyncMock(return_value={"messages": [{"id": "wamid.REPLY1"}]})
    monkeypatch.setattr(whatsapp_client, "send_text_message", send)

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": contact.phone, "message": "Yes, two left.", "purpose": "enquiry"},
        headers=headers_for(me),
    )

    assert res.status_code == 200, res.text
    assert send.await_count == 1


@pytest.mark.asyncio
async def test_an_unknown_number_can_be_answered_when_they_write_in(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    """
    A number that is not a customer yet still gets an answer.

    The inbox holds conversations with people the workspace has not saved as
    contacts. Their message is the basis for the reply, exactly as it is for a
    saved customer, and a refusal here would mean an unanswered enquiry.
    """
    from unittest.mock import AsyncMock

    from app.integrations.whatsapp_client import whatsapp_client
    from app.services.chat_service import ChatService

    me = make_workspace_user()
    tenant = db_session.get(Tenant, me.tenant_id)
    tenant.wa_phone_number_id = "PNIDCONSENT04"
    tenant.wa_access_token = "test-token"
    db_session.commit()

    number = "+919400008822"
    ChatService(db_session).save_incoming(me.tenant_id, number, "Do you have this in blue?")

    send = AsyncMock(return_value={"messages": [{"id": "wamid.REPLY2"}]})
    monkeypatch.setattr(whatsapp_client, "send_text_message", send)

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": number, "message": "We do, in medium.", "purpose": "enquiry"},
        headers=headers_for(me),
    )

    assert res.status_code == 200, res.text
    assert send.await_count == 1


@pytest.mark.asyncio
async def test_a_marketing_grant_is_one_click_and_a_date(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    Recording a yes is a source and a date, with a note if somebody wants one.

    It used to require typing the sentence the customer was shown. What the
    screen offers now is the five places a yes comes from, and the row's own
    timestamp is the date, which is what a request to show consent evidence asks
    for.
    """
    me = make_workspace_user()
    contact = _contact(db_session, me, name="Said yes in the shop", phone="+919400008833")

    res = await client.post(
        f"/v1/api/contacts/{contact.id}/consent",
        json={
            "channel": "whatsapp",
            "purpose": "marketing",
            "action": "granted",
            "source": "in_person",
            "note": "asked at the counter on the 14th",
        },
        headers=headers_for(me),
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["source"] == "in_person"
    assert body["created_at"], "a grant with no date is not evidence"

    summary = await client.get(f"/v1/api/contacts/{contact.id}/consent", headers=headers_for(me))
    marketing = summary.json()["whatsapp"]["marketing"]
    assert marketing["status"] == "granted"
    assert marketing["source"] == "in_person"
    assert marketing["at"]


@pytest.mark.asyncio
async def test_a_source_outside_the_five_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """The five sources are the list the screen offers; a sixth is a 422."""
    me = make_workspace_user()
    contact = _contact(db_session, me, name="Typo", phone="+919400008844")

    res = await client.post(
        f"/v1/api/contacts/{contact.id}/consent",
        json={
            "channel": "whatsapp",
            "purpose": "marketing",
            "action": "granted",
            "source": "someone told me",
        },
        headers=headers_for(me),
    )
    assert res.status_code == 422, res.text
