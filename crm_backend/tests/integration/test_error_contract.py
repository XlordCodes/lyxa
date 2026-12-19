# tests/integration/test_error_contract.py
"""
Every error the API returns has the same shape.

    {"error": {"code": ..., "message": ...}, "request_id": ..., "detail": ...}

`detail` is kept because the frontend reads it everywhere and FastAPI puts the
field list there for a 422. What the envelope adds is a stable `code` to branch
on, a `message` that is safe to show, `error.fields` for validation, and the
request id the log line for this failure is filed under.

These tests go through real routes: the point is the contract a client sees, not
the handler in isolation.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.errors import INTERNAL_MESSAGE
from app.main import app
from app.services.contact_service import ContactService

pytestmark = pytest.mark.asyncio


def _assert_envelope(response, expected_code: str):
    body = response.json()
    assert set(body) >= {"error", "request_id"}, f"missing envelope: {body}"
    assert body["error"]["code"] == expected_code, body
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    # The id in the body is the id on the response header, so a report from a
    # user lands on one log line.
    assert body["request_id"] == response.headers.get("X-Request-ID")
    return body


async def test_a_missing_token_is_one_envelope(client: AsyncClient):
    response = await client.get("/v1/api/contacts")

    assert response.status_code == 401
    body = _assert_envelope(response, "unauthenticated")
    assert body["detail"]


async def test_a_missing_resource_is_one_envelope(client: AsyncClient, auth_headers: dict):
    response = await client.get("/v1/api/finance/invoices/999999", headers=auth_headers)

    assert response.status_code == 404
    body = _assert_envelope(response, "not_found")
    assert body["detail"] == "Invoice not found"


async def test_a_validation_failure_names_the_field(client: AsyncClient, auth_headers: dict):
    response = await client.post("/v1/api/contacts", json={"phone": "+15550001111"}, headers=auth_headers)

    assert response.status_code == 422
    body = _assert_envelope(response, "invalid_request")
    # FastAPI's own list stays where clients already read it.
    assert isinstance(body["detail"], list)
    fields = body["error"]["fields"]
    assert fields, body
    assert any(entry["field"] == "name" for entry in fields), fields
    assert all(entry["message"] for entry in fields)


async def test_a_role_refusal_is_one_envelope(client: AsyncClient, make_workspace_user, headers_for):
    viewer = make_workspace_user(role="viewer")
    response = await client.post(
        "/v1/api/contacts",
        json={"name": "Should Not Exist", "phone": "+15550002222"},
        headers=headers_for(viewer),
    )

    assert response.status_code == 403
    _assert_envelope(response, "forbidden")


async def test_an_unhandled_error_is_a_500_with_no_internals(
    client: AsyncClient, auth_headers: dict, monkeypatch
):
    async def explode(*args, **kwargs):
        raise RuntimeError("connection to the billing database lost: secret-token=abc123")

    monkeypatch.setattr(ContactService, "list_contacts", explode)

    # raise_app_exceptions=False so the handler's response is what the caller
    # would actually receive, instead of the exception coming back through the
    # test transport.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as raw:
        response = await raw.get("/v1/api/contacts", headers=auth_headers)

    assert response.status_code == 500
    body = _assert_envelope(response, "internal_error")
    text = response.text
    for leak in ("Traceback", "RuntimeError", "secret-token", "abc123", "SELECT"):
        assert leak not in text, f"the 500 body leaked {leak!r}: {text}"


async def test_a_real_500_on_the_module_list_carries_no_internals(
    client: AsyncClient, auth_headers: dict, monkeypatch
):
    """
    The module card's sentence, proved against a real 500 rather than an
    intercepted network error.

    The card says "The module list could not be read." and then the reader's
    sentence. That is only honest if a 500 from this route really does produce
    the reader's sentence - the fixed one, with nothing of the failure inside it.
    """
    from app.api import modules as modules_api

    def explode(*args, **kwargs):
        raise RuntimeError("could not read module settings: password=hunter2")

    monkeypatch.setattr(modules_api, "_payload", explode)

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as raw:
        response = await raw.get("/v1/api/modules", headers=auth_headers)

    assert response.status_code == 500
    body = _assert_envelope(response, "internal_error")
    assert body["error"]["message"] == INTERNAL_MESSAGE
    for leak in ("hunter2", "RuntimeError", "Traceback", "module settings"):
        assert leak not in response.text, f"the 500 body leaked {leak!r}"


async def test_a_value_error_sentence_reaches_a_form_that_is_not_contacts(client: AsyncClient):
    """
    A password rule is prose our own validator wrote, and it is the case the
    reader now keeps rather than replacing with "needs a different value".

    Proven on the password-reset form so the behaviour is not only true of the
    one screen the auditor happened to try.
    """
    response = await client.post(
        "/v1/api/auth/password-reset/confirm",
        # Long enough to pass the length rule, so the rule that fires is the
        # validator's own prose rather than a length constraint.
        json={"token": "not-a-real-token", "new_password": "lowercase1!"},
    )

    assert response.status_code == 422, response.text
    fields = response.json()["error"]["fields"]
    assert fields, response.text
    # The validator's own words, on the field of the form that raised them -
    # not "needs a different value", which is what the reader used to answer.
    password = next(f for f in fields if f.get("field") == "new_password")
    assert password["type"] == "value_error", password
    assert "uppercase" in password["message"], password
