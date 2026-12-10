# tests/unit/test_email_client.py
"""
The Resend client's failure behaviour.

These talk to a real local HTTP server (the `resend_stub` fixture), so the code
under test is the one that runs in production: httpx builds the request, sends
it over a socket, and the answer comes back parsed. What is pinned here is the
part nobody exercises by hand - what happens when Resend is slow, down, or
unhappy - because that is what decides whether a Celery task hangs or retries.
"""

import pytest

from app.integrations.email_client import (
    ResendConnectionError,
    ResendError,
    send_email,
)

PAYLOAD = dict(
    api_key="re_test_key",
    sender="Acme <hello@acme.test>",
    to="customer@example.com",
    subject="Hello",
    html="<p>Hi</p>",
)


def test_a_send_posts_the_fields_resend_expects(resend_stub):
    result = send_email(**PAYLOAD)

    assert result == {"id": "resend-id"}
    request = resend_stub.requests[0]
    assert request["path"] == "/emails"
    assert request["headers"]["Authorization"] == "Bearer re_test_key"
    assert request["json"] == {
        "from": "Acme <hello@acme.test>",
        "to": ["customer@example.com"],
        "subject": "Hello",
        "html": "<p>Hi</p>",
    }


def test_a_server_error_is_retried_once_and_then_succeeds(resend_stub):
    resend_stub.responses = [(503, {"message": "upstream unavailable"}), (200, {"id": "second-try"})]

    assert send_email(**PAYLOAD) == {"id": "second-try"}
    assert len(resend_stub.requests) == 2


def test_two_server_errors_raise_after_exactly_two_attempts(resend_stub):
    resend_stub.responses = [(500, {"message": "boom"}), (500, {"message": "boom"})]

    with pytest.raises(ResendError) as raised:
        send_email(**PAYLOAD)

    assert raised.value.status_code == 500
    assert "boom" in str(raised.value)
    assert len(resend_stub.requests) == 2, "one retry means two attempts, not more"


def test_a_rejected_message_is_not_retried(resend_stub):
    resend_stub.responses = [(422, {"message": "invalid to field", "name": "validation_error"})]

    with pytest.raises(ResendError) as raised:
        send_email(**PAYLOAD)

    assert raised.value.status_code == 422
    assert "invalid to field" in str(raised.value)
    assert len(resend_stub.requests) == 1, "a 4xx is our mistake; repeating it changes nothing"


def test_rate_limiting_is_retried(resend_stub):
    resend_stub.responses = [(429, {"message": "slow down"}), (200, {"id": "after-wait"})]

    assert send_email(**PAYLOAD) == {"id": "after-wait"}
    assert len(resend_stub.requests) == 2


def test_a_slow_resend_is_a_connection_error_and_is_retried(resend_stub):
    # The server stalls past the client's timeout, twice.
    resend_stub.delay = 0.3

    with pytest.raises(ResendConnectionError):
        send_email(**PAYLOAD, timeout=0.05)

    assert len(resend_stub.requests) == 2, "a timeout is worth exactly one more attempt"


def test_an_unreachable_host_raises_a_connection_error(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "RESEND_API_BASE_URL", "http://127.0.0.1:1")

    with pytest.raises(ResendConnectionError):
        send_email(**PAYLOAD, timeout=0.5)
