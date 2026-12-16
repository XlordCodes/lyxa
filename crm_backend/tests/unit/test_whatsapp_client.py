# tests/unit/test_whatsapp_client.py
"""
The provider's two answers this client has to take seriously.

A 429 is Meta telling the workspace to slow down, and the header it sends says
for how long. Retrying through it without reading the header is how a number
gets throttled harder, so the wait is asserted here rather than assumed.

A 4xx is Meta refusing something a person can fix, and its sentence is the only
description of what to fix. It is kept on the exception instead of being
flattened into a status code.
"""

import httpx
import pytest

from app.integrations import whatsapp_client as client_module
from app.integrations.whatsapp_client import (
    WhatsAppAPIError,
    retry_after_seconds,
    whatsapp_client,
)

class FakeAsyncClient:
    """Answers a scripted list of responses, and records the calls."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, headers=None, json=None, params=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json})
        return self.responses.pop(0)

    async def get(self, url, headers=None, params=None, timeout=None):
        # httpx.get takes no json argument. The fake has to say so too: when it
        # accepted one, a GET that passed a body looked fine here and failed the
        # moment it ran against the real client.
        self.calls.append({"url": url, "headers": headers, "params": params})
        return self.responses.pop(0)


def _use(monkeypatch, fake):
    monkeypatch.setattr(client_module.httpx, "AsyncClient", lambda: fake)


def _sleeps(monkeypatch):
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(whatsapp_client, "_async_sleep", fake_sleep)
    return slept


# ---------------------------------------------------------------------------
# Reading Retry-After
# ---------------------------------------------------------------------------

def test_the_header_is_the_wait():
    assert retry_after_seconds({"Retry-After": "7"}, attempt=1) == 7.0


def test_an_absurd_header_is_capped():
    assert retry_after_seconds({"Retry-After": "9999"}, attempt=1) == 30.0


def test_without_a_header_the_wait_doubles():
    assert retry_after_seconds({}, attempt=1) == 2.0
    assert retry_after_seconds({}, attempt=2) == 4.0


def test_a_header_that_is_not_a_number_falls_back():
    assert retry_after_seconds({"Retry-After": "later"}, attempt=1) == 2.0


# ---------------------------------------------------------------------------
# A 429 is waited out
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_429_is_waited_out_and_the_send_retried(monkeypatch):
    fake = FakeAsyncClient([
        httpx.Response(429, headers={"Retry-After": "3"},
                       json={"error": {"message": "rate limited", "code": 4}}),
        httpx.Response(200, json={"messages": [{"id": "wamid.after-retry"}]}),
    ])
    _use(monkeypatch, fake)
    slept = _sleeps(monkeypatch)

    result = await whatsapp_client.send_template_async(
        phone_number_id="123", access_token="token", to_number="919999999999",
        template_name="hello_world",
    )

    assert result["messages"][0]["id"] == "wamid.after-retry"
    assert len(fake.calls) == 2
    assert slept == [3.0]


@pytest.mark.asyncio
async def test_a_429_on_every_attempt_is_reported_not_retried_forever(monkeypatch):
    limited = httpx.Response(429, headers={"Retry-After": "1"},
                             json={"error": {"message": "rate limited", "code": 4}})
    fake = FakeAsyncClient([limited, limited, limited])
    _use(monkeypatch, fake)
    slept = _sleeps(monkeypatch)

    with pytest.raises(WhatsAppAPIError) as raised:
        await whatsapp_client.send_template_async(
            phone_number_id="123", access_token="token", to_number="919999999999",
            template_name="hello_world",
        )

    assert len(fake.calls) == 3
    assert len(slept) == 2
    assert raised.value.status_code == 429


# ---------------------------------------------------------------------------
# Meta's refusal keeps its own words
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_refusal_carries_metas_code_and_sentence(monkeypatch):
    fake = FakeAsyncClient([
        httpx.Response(
            400,
            json={
                "error": {
                    "message": "(#131047) Re-engagement message",
                    "code": 131047,
                    "error_user_msg": "Message failed to send because more than 24 hours have passed",
                }
            },
        )
    ])
    _use(monkeypatch, fake)
    _sleeps(monkeypatch)

    with pytest.raises(WhatsAppAPIError) as raised:
        await whatsapp_client.send_text_message(
            phone_number_id="123", access_token="token", to_phone="919999999999",
            message="hello",
        )

    error = raised.value
    assert error.code == 131047
    assert error.status_code == 400
    # error_user_msg is the sentence written for the person sending.
    assert "more than 24 hours" in error.message


@pytest.mark.asyncio
async def test_the_business_account_endpoint_is_where_templates_go(monkeypatch):
    fake = FakeAsyncClient([
        httpx.Response(200, json={"id": "meta-tpl-1", "status": "PENDING"})
    ])
    _use(monkeypatch, fake)
    _sleeps(monkeypatch)

    await whatsapp_client.create_template(
        waba_id="WABA-9", access_token="token", name="order_dispatched",
        language="en_US", category="UTILITY", components=[{"type": "BODY", "text": "Hi"}],
    )

    assert fake.calls[0]["url"].endswith("/WABA-9/message_templates")
    assert fake.calls[0]["json"]["name"] == "order_dispatched"


@pytest.mark.asyncio
async def test_the_template_list_is_a_get_that_carries_no_body(monkeypatch):
    """
    The sync that tells a workspace what Meta has approved is a GET. httpx's
    get() has no json argument, so passing a body to every call made this one
    raise a TypeError before the request left the process - the workspace saw a
    failed sync with nothing to fix.
    """
    fake = FakeAsyncClient([
        httpx.Response(200, json={"data": [{"id": "meta-tpl-1", "status": "APPROVED"}]})
    ])
    _use(monkeypatch, fake)
    _sleeps(monkeypatch)

    answer = await whatsapp_client.list_templates(waba_id="WABA-9", access_token="token")

    assert answer["data"][0]["status"] == "APPROVED"
    assert fake.calls[0]["url"].endswith("/WABA-9/message_templates")
    assert fake.calls[0]["params"]["fields"].startswith("id,name,language,status")


@pytest.mark.asyncio
async def test_a_recipient_reaches_meta_as_digits_with_no_plus(monkeypatch):
    """
    The workspace stores a number canonically, with a plus. Meta's Cloud API
    wants digits in the "to" field and answers 400 for a plus, so every payload
    the client builds has to strip it - the text send, the document send and the
    template send alike.
    """
    fake = FakeAsyncClient([
        httpx.Response(200, json={"messages": [{"id": "wamid.1"}]}),
        httpx.Response(200, json={"messages": [{"id": "wamid.2"}]}),
        httpx.Response(200, json={"messages": [{"id": "wamid.3"}]}),
    ])
    _use(monkeypatch, fake)
    _sleeps(monkeypatch)

    await whatsapp_client.send_text_message(
        phone_number_id="PN-1", access_token="token", to_phone="+91 94442 85541", message="Hi"
    )
    await whatsapp_client.send_document_message(
        phone_number_id="PN-1", access_token="token", to_phone="+919444285541",
        media_id="media-1", filename="invoice.pdf",
    )
    await whatsapp_client.send_template_async(
        phone_number_id="PN-1", access_token="token", to_number="00919444285541",
        template_name="order_dispatched",
    )

    assert [call["json"]["to"] for call in fake.calls] == [
        "919444285541",
        "919444285541",
        "919444285541",
    ]
