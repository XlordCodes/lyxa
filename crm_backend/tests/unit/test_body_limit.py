# tests/unit/test_body_limit.py
"""
Module: Body Size Limit
Context: Pod B - Security

Before this, every endpoint read whatever it was sent. A 20 MB post to the
unauthenticated WhatsApp webhook was read in full and only then had its
signature checked, so memory was the only limit and an anonymous caller
decided how much of it to spend.

These tests drive the middleware the way the server does: a declared
Content-Length, and a streamed body that declares none.
"""

import pytest

from app.core.body_limit import (
    DEFAULT_LIMIT_BYTES,
    WEBHOOK_LIMIT_BYTES,
    BodySizeLimitMiddleware,
    limit_for,
)


class EchoApp:
    """Reads the whole body, then answers 200. Records that it ran."""

    def __init__(self):
        self.called = False
        self.body = b""

    async def __call__(self, scope, receive, send):
        self.called = True
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            self.body += message.get("body", b"")
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def _scope(path="/v1/api/messages", content_length=None):
    headers = [(b"content-type", b"application/json")]
    if content_length is not None:
        headers.append((b"content-length", str(content_length).encode()))
    return {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": headers,
    }


def _receive_from(chunks):
    """A receive callable that hands over the chunks, then disconnects."""
    pending = list(chunks)

    async def receive():
        if pending:
            body = pending.pop(0)
            return {
                "type": "http.request",
                "body": body,
                "more_body": bool(pending),
            }
        return {"type": "http.disconnect"}

    return receive


async def _run(middleware, scope, chunks):
    sent = []

    async def send(message):
        sent.append(message)

    await middleware(scope, _receive_from(chunks), send)
    return sent


@pytest.mark.asyncio
async def test_a_declared_length_over_the_cap_is_refused_before_the_app_runs():
    app = EchoApp()
    middleware = BodySizeLimitMiddleware(app)
    scope = _scope(content_length=DEFAULT_LIMIT_BYTES + 1)

    sent = await _run(middleware, scope, [b""])

    assert app.called is False, "the body was never read"
    assert sent[0]["status"] == 413


@pytest.mark.asyncio
async def test_a_streamed_body_over_the_cap_is_refused_and_its_answer_discarded():
    app = EchoApp()
    middleware = BodySizeLimitMiddleware(app)
    scope = _scope(content_length=None)
    chunk = b"a" * (DEFAULT_LIMIT_BYTES // 2 + 1)

    sent = await _run(middleware, scope, [chunk, chunk, chunk])

    statuses = [message["status"] for message in sent if message["type"] == "http.response.start"]
    assert statuses == [413], "the app's answer about half a request is not sent"
    assert all(
        message.get("body") != b"ok" for message in sent if message["type"] == "http.response.body"
    )


@pytest.mark.asyncio
async def test_a_body_under_the_cap_is_passed_through_untouched():
    app = EchoApp()
    middleware = BodySizeLimitMiddleware(app)
    scope = _scope(content_length=4)

    sent = await _run(middleware, scope, [b"ping"])

    assert app.called is True
    assert app.body == b"ping"
    assert sent[0]["status"] == 200


def test_a_webhook_body_may_be_large():
    """A WhatsApp payload with media metadata is legitimately bigger than JSON."""
    assert limit_for("/v1/api/webhooks/whatsapp") == WEBHOOK_LIMIT_BYTES
    assert WEBHOOK_LIMIT_BYTES > DEFAULT_LIMIT_BYTES
    assert limit_for("/v1/api/messages") == DEFAULT_LIMIT_BYTES
