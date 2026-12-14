# tests/unit/test_vendor_error_leak.py
"""
What a provider failure may put in front of a person.

A provider exception carries the request URL, sometimes the token, and SDK
internals. All of that belongs in the log against the request id. The person
reading a campaign row, the customer reading an error, and the notification that
says the credentials were refused must never receive it.
"""

import logging

import pytest

from app.core.config import settings
from app.core.errors import INTERNAL_MESSAGE, error_body, internal_error
from app.integrations.whatsapp_client import WhatsAppAPIError
from app.services.bulk_service import failure_reason

SECRET = "EAAG-super-secret-token-123"
VENDOR_URL = "https://graph.facebook.com/v20.0/123456789/messages"


def _provider_error() -> WhatsAppAPIError:
    return WhatsAppAPIError(
        f"401 Unauthorized calling {VENDOR_URL} with Bearer {SECRET}",
        code=190,
        status_code=401,
    )


def _assert_clean(text: str) -> None:
    assert SECRET not in text
    assert "graph.facebook.com" not in text


def test_a_provider_failure_reaches_the_row_as_one_sentence(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    reason = failure_reason(_provider_error())
    _assert_clean(reason)
    assert "provider rejected" in reason


def test_development_keeps_the_raw_text_and_that_is_deliberate(monkeypatch):
    """
    In development the raw text is the only thing a person can act on, so it is
    kept there. This test exists so nobody "fixes" that into production.
    """
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    assert SECRET in failure_reason(_provider_error())


def test_an_unexpected_exception_does_not_become_the_customer_message(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    _assert_clean(failure_reason(KeyError(f"token {SECRET} at {VENDOR_URL}")))


def test_the_500_body_is_one_sentence_and_the_cause_goes_to_the_log(caplog):
    exc = RuntimeError(f"could not reach {VENDOR_URL} with {SECRET}")
    with caplog.at_level(logging.ERROR):
        raised = internal_error("sending a campaign", exc)

    assert raised.detail == INTERNAL_MESSAGE
    _assert_clean(raised.detail)

    body = error_body(raised.status_code, raised.detail)
    assert "detail" not in body
    _assert_clean(str(body))

    # The cause is not lost: it is in the log, against the request id.
    assert SECRET in caplog.text
    assert VENDOR_URL in caplog.text


def test_a_provider_error_code_is_what_gets_recorded_not_its_message():
    exc = _provider_error()
    assert str(exc.code) == "190"
    assert exc.status_code == 401
