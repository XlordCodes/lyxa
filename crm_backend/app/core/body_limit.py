# app/core/body_limit.py
"""
Refuse a request body that is too large, before it is in memory.

Without this, every endpoint reads whatever it is sent: a 20 MB post to the
unauthenticated WhatsApp webhook was read in full and only then had its
signature checked. Memory was the only limit, which makes an oversized body a
cheap way to exhaust a process.

Two checks, because they cover different clients:

1. A declared ``Content-Length`` over the cap is refused before the app runs.
2. A chunked body has no length to check, so the receive stream is counted and
   the request is abandoned once the cap is passed.

The caps are per route prefix. A webhook is allowed to be large: a WhatsApp
payload with media metadata legitimately is. Everything else is a JSON body and
has no business being megabytes.

The refusal is a plain 413 with one sentence. A person who sends too much should
learn that the request was too big, not that their JSON was malformed, which is
what the framework's 422 would tell them.
"""

import json
import logging

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_body

logger = logging.getLogger(__name__)

# A JSON body. Every current endpoint fits in this by a wide margin.
DEFAULT_LIMIT_BYTES = 1 * 1024 * 1024

# Webhook payloads carry provider metadata for media messages.
WEBHOOK_LIMIT_BYTES = 16 * 1024 * 1024

ROUTE_LIMITS: tuple[tuple[str, int], ...] = (
    ("/v1/api/webhooks/", WEBHOOK_LIMIT_BYTES),
)

PAYLOAD_TOO_LARGE = (
    "That request is too big for us to accept. Nothing was changed. "
    "Send less data in one request."
)


class BodyTooLarge(Exception):
    """Raised out of the receive stream so the app stops reading."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(f"request body exceeded {limit} bytes")


def limit_for(path: str) -> int:
    """The cap for a path: the webhook cap under a webhook prefix, the JSON cap otherwise."""
    for prefix, limit in ROUTE_LIMITS:
        if path.startswith(prefix):
            return limit
    return DEFAULT_LIMIT_BYTES


class BodySizeLimitMiddleware:
    """ASGI middleware: cap the body of every HTTP request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = limit_for(scope.get("path", ""))
        declared = None
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = None
                break

        if declared is not None and declared > limit:
            logger.warning(
                "Rejected %s %s: content-length %s over the %s byte limit",
                scope.get("method"),
                scope.get("path"),
                declared,
                limit,
            )
            await self._refuse(send)
            return

        received = 0
        too_large = False

        async def limited_receive() -> Message:
            nonlocal received, too_large
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    logger.warning(
                        "Rejected %s %s: body passed the %s byte limit while streaming",
                        scope.get("method"),
                        scope.get("path"),
                        limit,
                    )
                    too_large = True
                    # Tell the app the body ended here. Whatever it makes of the
                    # truncated body is discarded below: an answer about half a
                    # request is not an answer about this one.
                    return {"type": "http.request", "body": b"", "more_body": False}
            return message

        async def guarded_send(message: Message) -> None:
            # A body we stopped reading has no response worth forwarding: the
            # app is answering a request it only half saw.
            if too_large:
                return
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except BodyTooLarge:
            pass

        if too_large:
            await self._refuse(send)

    async def _refuse(self, send: Send) -> None:
        payload = json.dumps(error_body(413, PAYLOAD_TOO_LARGE)).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(payload)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": payload})
