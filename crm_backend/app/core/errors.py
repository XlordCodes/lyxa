# app/core/errors.py
"""
Module: Error Envelope
Context: Core Architecture.

One shape for every error the API returns, so a client can render a failure
without guessing which route produced it:

    {
      "error": {"code": "not_found", "message": "Invoice not found"},
      "request_id": "0f1c...",
      "detail": "Invoice not found"          # kept for existing clients
    }

`detail` stays because every screen in the frontend reads it, and FastAPI's own
validation error puts the field list there. Removing it would break working
error messages to gain nothing: the envelope adds `error.code` (stable, for
branching), `error.message` (human, safe to show) and, for validation errors,
`error.fields` (which field, in words), without taking anything away.

A 500 says nothing about the failure. It carries the request id, the full
traceback goes to the log against that id, and the body never contains a stack
trace, a query, or an internal message.
"""

import logging
from decimal import Decimal

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.context import get_request_id

logger = logging.getLogger(__name__)

class Refusal(ValueError):
    """
    A refusal with a sentence a person can act on.

    Every one of these used to be a bare ``ValueError``, and a bare ValueError
    that reached the edge of the request became a 500: the person got "something
    went wrong on our side" for a rule the product had already written a sentence
    about. Attaching a document to an invoice this workspace issued was the case
    that surfaced it - the refusal existed, it just never arrived.

    It subclasses ValueError on purpose. Every route that already catches
    ValueError to choose its own status keeps working unchanged, and anything
    that escapes is answered with its own sentence instead of a 500.

    ``status_code`` defaults to 400; a refusal that means "not here" passes 404
    and one that means "not in this state" passes 409.
    """

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# A stable code per status, so a client can branch on something that does not
# change when a message is reworded.
CODE_FOR_STATUS = {
    400: "bad_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "invalid_request",
    429: "rate_limited",
    500: "internal_error",
    502: "upstream_failed",
    503: "unavailable",
    504: "upstream_timeout",
}

# A 500 body normally carries one fixed sentence, because a handler that
# stringifies an exception into its detail is how driver and provider text
# reached callers. A few failures can say something true and specific about the
# *effect* rather than the cause - that a failed bulk write applied nothing -
# and those sentences are listed here. Only an exact match gets through; the
# cause still goes to the log against the request id.
SAFE_500_MESSAGES = frozenset({
    "The import failed and nothing was applied.",
    "The delete failed and nothing was applied.",
    "The update failed and nothing was applied.",
    # A send the provider may already have accepted is the opposite case: the
    # true sentence is that we do not know, and replacing it with "nothing you
    # did caused it" would be a lie about a message that may be on its way.
    "We could not confirm the WhatsApp message was sent. "
    "Check the conversation before resending.",
})

# What a 500 tells the caller when there is nothing specific and true to say.
INTERNAL_MESSAGE = (
    "Something went wrong on our side. Nothing you did caused it. "
    "Quote the request id if you report it."
)


def internal_error(
    context: str,
    exc: BaseException | None = None,
    message: str | None = None,
) -> HTTPException:
    """
    The 500 for a failure nobody planned for.

    The cause goes to the log against the request id; the caller gets one
    sentence. `message` is for the cases where something specific and true can
    be said, such as that nothing was sent. It must never carry exception text:
    that is how driver and provider messages ended up in response bodies.
    """
    logger.error(
        "Internal failure: %s",
        context,
        exc_info=exc,
        extra={"request_id": get_request_id(), "context": context},
    )
    return HTTPException(status_code=500, detail=message or INTERNAL_MESSAGE)


def error_body(
    status_code: int,
    message: str,
    detail=None,
    code: str | None = None,
    fields: list[dict] | None = None,
) -> dict:
    """The one error body. `detail` is only included when the caller has one."""
    body = {
        "error": {
            "code": code or CODE_FOR_STATUS.get(status_code, "error"),
            "message": message,
        },
        "request_id": get_request_id(),
    }
    if detail is not None:
        body["detail"] = detail
    if fields:
        body["error"]["fields"] = fields
    return body


def _headers(extra: dict | None = None) -> dict | None:
    """
    Carry the request id on the response itself.

    For a 500 this is the only place it can be set: the exception unwinds
    through the request middleware, so the header it would normally add never
    gets added.
    """
    request_id = get_request_id()
    if not request_id:
        return extra
    return {**(extra or {}), "X-Request-ID": request_id}


def _field_errors(exc: RequestValidationError) -> list[dict]:
    """Which field failed, and why, in the shape a form can render."""
    fields = []
    for error in exc.errors():
        location = [str(part) for part in error.get("loc", ()) if part not in ("body", "query", "path")]
        entry = {
            "field": ".".join(location) or "body",
            "message": error.get("msg", "Invalid value"),
            "type": error.get("type", "value_error"),
        }
        # The number the constraint is about, when there is one, so the sentence
        # a person reads can say it ("use 40 characters or fewer") instead of
        # Pydantic's own words ("String should have at most 40 characters").
        # Only a number travels: Pydantic's ctx can carry exception objects,
        # which are not JSON. A Decimal is a number - Pydantic hands one for any
        # Decimal field, which is every money column, so keeping only int and
        # float dropped the limit on every price range and the sentence fell back
        # to "this is too small".
        ctx = error.get("ctx") or {}
        for key in ("max_length", "min_length", "gt", "ge", "lt", "le"):
            value = ctx.get(key)
            if isinstance(value, bool):
                continue
            if isinstance(value, Decimal):
                entry["limit"] = float(value) if value != value.to_integral_value() else int(value)
                break
            if isinstance(value, (int, float)):
                entry["limit"] = value
                break
        fields.append(entry)
    return fields


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """
    A raise HTTPException keeps its status and its detail, and gains the envelope.

    Except a 500. Whatever a handler put in its detail, a 500 body is built
    here from the fixed sentence and the cause is logged against the request
    id, so a handler that stringifies an exception cannot leak it. The one
    exception is a sentence listed in SAFE_500_MESSAGES, which says what
    happened to the request rather than why it broke. A 503 keeps
    its detail on purpose: "AI Service not configured" is a true and useful
    thing to tell someone, and it is not exception text.
    """
    detail = exc.detail
    if exc.status_code == 500:
        if isinstance(detail, str) and detail and detail != INTERNAL_MESSAGE:
            logger.error(
                "500 on %s %s: %s",
                request.method,
                request.url.path,
                detail,
                extra={"request_id": get_request_id()},
            )
        message = (
            detail
            if isinstance(detail, str) and detail in SAFE_500_MESSAGES
            else INTERNAL_MESSAGE
        )
        return JSONResponse(
            status_code=500,
            content=error_body(500, message),
            headers=_headers(getattr(exc, "headers", None)),
        )
    message = detail if isinstance(detail, str) and detail else (str(detail) or "Request failed")

    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(exc.status_code, message, detail=detail),
        headers=_headers(getattr(exc, "headers", None)),
    )


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """
    A body or query that does not validate answers 422 with the field list in
    `error.fields`, and FastAPI's own list stays in `detail` so nothing that
    already reads it breaks.
    """
    fields = _field_errors(exc)
    return JSONResponse(
        status_code=422,
        content=error_body(
            422,
            "Some fields need fixing.",
            # Pydantic puts the original exception object in `ctx`, which is not
            # JSON; FastAPI's own handler encodes it for the same reason.
            detail=jsonable_encoder(exc.errors()),
            fields=fields,
        ),
        headers=_headers(),
    )


def _cors_headers(request: Request) -> dict:
    """
    The CORS headers a 500 would otherwise lose.

    This handler is registered for ``Exception``, so Starlette runs it in the
    outermost error middleware - outside the CORS middleware that puts the
    headers on every other response. A browser therefore sees a 500 with no
    ``Access-Control-Allow-Origin``, calls it a network failure, and the screen
    says "check your connection" when the connection was fine and the server
    failed. That sentence is a lie the person cannot check, so the header is
    added here, for the same origins the middleware allows and no others.
    """
    origin = request.headers.get("origin")
    if not origin:
        return {}
    try:
        from app.main import cors_origins

        allowed = cors_origins()
    except Exception:  # a settings problem must not hide the original failure
        return {}
    if origin not in allowed:
        return {}
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Credentials": "true",
        "Vary": "Origin",
    }


def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    The last resort: a bug, not a decision. The caller gets a 500 with the
    request id and nothing else; the traceback goes to the log under that id.
    """
    request_id = get_request_id()
    logger.error(
        "Unhandled error serving %s %s",
        request.method,
        request.url.path,
        exc_info=exc,
        extra={"request_id": request_id, "path": request.url.path},
    )
    return JSONResponse(
        status_code=500,
        content=error_body(500, INTERNAL_MESSAGE),
        headers={**_headers(), **_cors_headers(request)},
    )


async def body_too_large_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    A body past the cap: 413 with the sentence that says so.

    Raised from the receive stream, so it arrives here rather than through the
    middleware that counted it.
    """
    from app.core.body_limit import PAYLOAD_TOO_LARGE

    return JSONResponse(
        status_code=413,
        content=error_body(413, PAYLOAD_TOO_LARGE),
        headers=_headers(),
    )


async def refusal_handler(request: Request, exc: Refusal) -> JSONResponse:
    """
    A refusal is a decision, not a bug: it keeps its own sentence and its status.

    Logged at warning without a traceback, because there is nothing to trace - a
    rule was applied. A refusal that was never meant to reach a person (a bug
    raising one) is still visible in the log with the path it came from.
    """
    logger.warning(
        "refused %s %s: %s",
        request.method,
        request.url.path,
        exc.message,
        extra={"request_id": get_request_id(), "path": request.url.path},
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(exc.status_code, exc.message),
        headers=_headers(),
    )


def install_error_handlers(app: FastAPI) -> None:
    """Register the handlers. Called once, from main."""
    from app.core.body_limit import BodyTooLarge

    app.add_exception_handler(Refusal, refusal_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(BodyTooLarge, body_too_large_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
