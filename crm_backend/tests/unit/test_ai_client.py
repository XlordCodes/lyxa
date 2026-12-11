# tests/unit/test_ai_client.py
"""
One client, built in one place, with the settings that matter applied.

The SDK default is a 600 second read timeout with two retries, which can hold a
request worker for half an hour. Every AI path goes through this function, so
these are the properties worth pinning: no key means no client, and the
timeout, retries and host are the configured ones rather than the defaults.
"""

from app.core.ai import build_client
from app.core.config import settings


def test_no_key_means_no_client(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    assert build_client() is None


def test_the_client_carries_the_bounded_settings(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(settings, "AI_REQUEST_TIMEOUT_SECONDS", 12.0)
    monkeypatch.setattr(settings, "AI_MAX_RETRIES", 1)

    client = build_client()

    assert client.timeout == 12.0
    assert client.max_retries == 1


def test_a_configured_host_is_used(monkeypatch):
    """
    A stub provider is how the whole ask path is exercised without a key.
    Unset, the SDK keeps its own host.
    """
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(settings, "AI_BASE_URL", "http://127.0.0.1:8099/v1")

    client = build_client()

    assert str(client.base_url).rstrip("/").endswith("8099/v1")
