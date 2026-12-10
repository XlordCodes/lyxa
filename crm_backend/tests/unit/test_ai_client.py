# tests/unit/test_ai_client.py
"""
The model client has to fail in seconds, not in half an hour.

The OpenAI SDK defaults to a 600 second read timeout with two retries. Nothing
in the services set it, so a hung call could hold a request worker for thirty
minutes - and the tenacity retry around the call multiplies that again.
"""

from app.core import ai


def test_the_client_has_a_bounded_timeout_and_few_retries(monkeypatch):
    monkeypatch.setattr(ai.settings, "OPENAI_API_KEY", "sk-test-key", raising=False)

    client = ai.build_client()

    assert client is not None
    # A float is stored as-is; a Timeout object exposes .read.
    read_timeout = getattr(client.timeout, "read", client.timeout)
    assert read_timeout == ai.settings.AI_REQUEST_TIMEOUT_SECONDS
    assert read_timeout <= 60, "a model call must not hold a worker for a minute"
    assert client.max_retries == ai.settings.AI_MAX_RETRIES
    assert client.max_retries <= 1, "the service layer already retries with backoff"


def test_no_key_means_no_client(monkeypatch):
    monkeypatch.setattr(ai.settings, "OPENAI_API_KEY", None, raising=False)

    assert ai.build_client() is None
