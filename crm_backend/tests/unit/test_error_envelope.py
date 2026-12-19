# tests/unit/test_error_envelope.py
"""
Module: Error Envelope
Context: Pod B - Security

Eleven handlers used to answer a failure with the exception's own text in the
body: driver messages, provider messages, whatever the library said. The 500
body is built here from a fixed sentence, so a handler cannot leak one even if
it tries to.
"""

import json

import pytest
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from app.core import errors


def _request(path="/v1/api/messages"):
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": path,
            "headers": [],
            "query_string": b"",
        }
    )


@pytest.mark.asyncio
async def test_a_500_body_never_carries_the_exception_text():
    exc = StarletteHTTPException(
        status_code=500,
        detail="psycopg2: connection to 10.0.0.7:5432 refused, password authentication failed",
    )

    response = await errors.http_exception_handler(_request(), exc)
    body = json.loads(response.body)

    assert "10.0.0.7" not in response.body.decode()
    assert body["error"]["message"] == errors.INTERNAL_MESSAGE
    assert body["error"]["code"] == "internal_error"


@pytest.mark.asyncio
async def test_a_503_keeps_its_detail():
    """'AI Service not configured' is a true thing to say, and not exception text."""
    exc = StarletteHTTPException(status_code=503, detail="AI Service not configured (Missing API Key).")

    response = await errors.http_exception_handler(_request("/v1/api/ai/replies/1"), exc)
    body = json.loads(response.body)

    assert body["error"]["message"] == "AI Service not configured (Missing API Key)."
    assert body["error"]["code"] == "unavailable"


@pytest.mark.asyncio
async def test_a_404_keeps_its_detail():
    exc = StarletteHTTPException(status_code=404, detail="Message not found")

    response = await errors.http_exception_handler(_request(), exc)
    body = json.loads(response.body)

    assert body["error"]["message"] == "Message not found"
    assert body["error"]["code"] == "not_found"


def test_internal_error_returns_a_500_with_the_fixed_sentence():
    exc = errors.internal_error("test context", RuntimeError("secret detail"))

    assert exc.status_code == 500
    assert exc.detail == errors.INTERNAL_MESSAGE


def test_a_field_carries_the_number_its_constraint_is_about():
    """
    The reader says "use 40 characters or fewer" instead of Pydantic's "String
    should have at most 40 characters" - which names a type the person is not
    looking at. The number travels with the field so the sentence can use it, and
    only a plain number travels: Pydantic's ctx can hold exception objects, which
    are not JSON.
    """
    from pydantic import BaseModel, Field, ValidationError

    from app.core.errors import _field_errors
    from fastapi.exceptions import RequestValidationError

    class Sku(BaseModel):
        sku: str = Field(..., max_length=40)

    try:
        Sku(sku="x" * 41)
    except ValidationError as exc:
        fields = _field_errors(RequestValidationError(exc.errors()))

    assert fields[0]["field"] == "sku"
    assert fields[0]["type"] == "string_too_long"
    assert fields[0]["limit"] == 40
