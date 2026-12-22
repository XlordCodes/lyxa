# tests/integration/test_the_daily_send_cap_caps_the_day.py
"""
The class this covers: **a limit that only one door was watching.**

`SEND_DAILY_QUOTA` is the workspace's daily allowance of messages. It was
enforced by the campaign path and counted by the campaign path, so a workspace
that sent by hand - a reply from the Inbox, a template, an invoice - spent none
of it. The number on the screen said what was left of the day, and the day did
not include most of what was sent.

The cap exists because a WhatsApp number that suddenly sends far more than
usual is the pattern Meta's quality rating reacts to, and the number is the one
asset in this product that cannot be recovered by trying again. A cap that only
counts campaigns does not protect the number from the person typing.

Every send that reaches the provider now asks the allowance first and counts
itself after the provider takes it, so the refusal and the counter agree.
"""

import uuid
from unittest.mock import AsyncMock

import pytest
import redis as redis_lib
from httpx import AsyncClient

from app.core.cache import redis_kwargs
from app.core.config import settings
from app.services import send_quota
from app.services.chat_service import ChatService

pytestmark = pytest.mark.asyncio


@pytest.fixture
def customer(db_session, test_user):
    """
    A customer who wrote in, with credentials and consent, on a number of this
    run's own.

    The number is unique per run because the per-contact throttle counts per
    number and its window outlives a rolled-back test: a fixed number makes the
    second run of this file fail on the throttle instead of on the cap.
    """
    from app.models.crm import Contact
    from app.models.tenant import Tenant
    from app.services.consent_service import ConsentService

    number = f"+9198{uuid.uuid4().int % 10**8:08d}"

    tenant = db_session.query(Tenant).filter(Tenant.id == test_user.tenant_id).one()
    tenant.wa_phone_number_id = "109900000000003"
    tenant.wa_access_token = "EAAG_test"
    db_session.add(tenant)
    db_session.commit()

    contact = Contact(tenant_id=test_user.tenant_id, name="Cap Customer", phone=number, owner_id=test_user.id)
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    ConsentService(db_session).record(
        test_user.tenant_id, contact.id, "whatsapp", "service", "granted",
        basis="inbound", note="they wrote in first",
    )
    return number


@pytest.fixture
def one_a_day(monkeypatch, customer, db_session, test_user):
    """A workspace allowed one message today, with a provider that accepts."""
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 1)
    # The counter lives in Redis and outlives a rolled-back test, so clear this
    # workspace's key rather than inheriting yesterday's run.
    redis_lib.Redis(**redis_kwargs(), decode_responses=True).delete(
        send_quota.quota_key(test_user.tenant_id)
    )

    # A different provider id per call: two sends reusing one id would fail on
    # the message table's uniqueness, which is a different failure than the cap.
    counter = {"n": 0}

    async def provider(*args, **kwargs):
        counter["n"] += 1
        return {"messages": [{"id": f"wamid.out.cap.{uuid.uuid4().hex}"}]}

    monkeypatch.setattr("app.api.whatsapp.whatsapp_client.send_text_message", AsyncMock(side_effect=provider))
    return customer


async def _send_text(client, headers, number, message="A reply to a customer"):
    return await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": number, "message": message, "purpose": "service"},
        headers=headers,
    )


async def test_a_message_sent_by_hand_spends_the_day(
    client: AsyncClient, auth_headers, db_session, test_user, one_a_day
):
    """
    The whole finding, in two sends: the first is allowed and counted, the
    second is refused, and the refusal says what is left.
    """
    number = one_a_day
    ChatService(db_session).save_incoming(
        test_user.tenant_id, number, "hello", message_id=f"wamid.{uuid.uuid4().hex}"
    )

    first = await _send_text(client, auth_headers, number)
    assert first.status_code == 200, first.text
    assert send_quota.used(test_user.tenant_id) == 1, "the day now has one message in it"

    second = await _send_text(client, auth_headers, number, message="And another one")
    assert second.status_code == 429, second.text
    detail = second.json()["detail"]
    assert "can send 1 messages a day" in detail, detail
    assert "0 left today" in detail, detail
    assert "not sent" in detail, detail

    # The refused send did not spend the day.
    assert send_quota.used(test_user.tenant_id) == 1


async def test_the_campaign_path_sees_what_was_sent_by_hand(
    client: AsyncClient, auth_headers, db_session, test_user, one_a_day
):
    """
    The counter is one counter. A campaign started after a hand-sent message
    must see the day it has already spent, not a fresh allowance.
    """
    from fastapi import HTTPException

    number = one_a_day
    ChatService(db_session).save_incoming(
        test_user.tenant_id, number, "hello", message_id=f"wamid.{uuid.uuid4().hex}"
    )
    assert (await _send_text(client, auth_headers, number)).status_code == 200

    with pytest.raises(HTTPException) as refusal:
        send_quota.check(test_user.tenant_id, 1)
    assert refusal.value.status_code == 429
    assert "0 left today" in refusal.value.detail
