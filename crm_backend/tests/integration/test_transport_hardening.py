# tests/integration/test_transport_hardening.py
"""
How the app's own connections are protected, and what it is allowed to say when
one of them fails.

Two separate things are checked here, and they are separate on purpose:

- the settings that decide whether Postgres and Redis are encrypted and
  authenticated. Unset means the driver's default, which for a libpq URL is
  "encrypt if the server offers it, verify nothing". That is not protection
  against a machine in the middle, so a deployment has to say what it wants.
- what a failure is allowed to say out loud. A driver message can quote the
  connection string it was given, and a connection string carries the password.

Neither of these can be proven by a test to be *in effect* on a real host - that
is a deployment property, and it is reported as one. What is provable here is
that the code asks for it, and that it never repeats a credential.
"""

import logging

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

from app.core import cache
from app.core.celery_app import _redis_url
from app.core.config import settings
from app.core.redaction import redact_secrets
from app.database import ssl_connect_args

SECRET = "s3cr3t-Pa55word"
DSN = f"postgresql://crm_app:{SECRET}@db.internal:5432/crm"


# --- what the code asks for -------------------------------------------------


def test_database_tls_is_not_invented_when_it_is_not_configured(monkeypatch):
    """
    Unset settings leave the driver alone.

    A default here would change how every existing deployment connects the
    moment it upgrades, and a wrong default is worse than an explicit one.
    """
    monkeypatch.setattr(settings, "DATABASE_SSLMODE", None)
    monkeypatch.setattr(settings, "DATABASE_SSLROOTCERT", None)
    assert ssl_connect_args() == {}


def test_database_tls_is_passed_through_when_it_is_configured(monkeypatch):
    """
    verify-full is the only mode that checks the certificate and the hostname.

    The app does not choose it - a deployment does - but it has to be able to
    hand it to the driver along with the CA that makes verification possible.
    """
    monkeypatch.setattr(settings, "DATABASE_SSLMODE", "verify-full")
    monkeypatch.setattr(settings, "DATABASE_SSLROOTCERT", "/etc/ssl/rds-ca.pem")
    assert ssl_connect_args() == {
        "sslmode": "verify-full",
        "sslrootcert": "/etc/ssl/rds-ca.pem",
    }


def test_redis_carries_a_password_and_tls_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_PASSWORD", "redis-secret")
    monkeypatch.setattr(settings, "REDIS_SSL", True)

    kwargs = cache.redis_kwargs()

    assert kwargs["password"] == "redis-secret"
    assert kwargs["ssl"] is True


def test_redis_is_plain_when_nothing_is_configured(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_PASSWORD", None)
    monkeypatch.setattr(settings, "REDIS_SSL", False)

    kwargs = cache.redis_kwargs()

    assert "password" not in kwargs
    assert "ssl" not in kwargs


def test_the_broker_url_matches_the_cache_and_escapes_the_password(monkeypatch):
    """
    Celery and the cache must not disagree about credentials, and a password
    with a character that means something in a URL must not break the URL.
    """
    monkeypatch.setattr(settings, "REDIS_PASSWORD", "p@ss:word/with?symbols")
    monkeypatch.setattr(settings, "REDIS_SSL", True)
    monkeypatch.setattr(settings, "REDIS_HOST", "redis.internal")
    monkeypatch.setattr(settings, "REDIS_PORT", 6380)
    monkeypatch.setattr(settings, "REDIS_DB", 2)

    url = _redis_url()

    assert url.startswith("rediss://")
    assert "p%40ss%3Aword%2Fwith%3Fsymbols" in url, "the password has to be URL-escaped"
    assert url.endswith("redis.internal:6380/2")


# --- what a failure is allowed to say ---------------------------------------


def test_the_readiness_probe_never_returns_the_connection_string(monkeypatch):
    """
    /ops/ready answers without authentication, so its body is the one place a
    password must never appear - and it used to append the driver's message,
    which can quote the DSN.
    """
    from app.core import health

    class _BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception(f"could not connect to {DSN}"))

    with pytest.raises(HTTPException) as raised:
        health.readiness(db=_BrokenSession())

    assert raised.value.status_code == 503
    body = str(raised.value.detail)
    assert SECRET not in body
    assert "postgresql://" not in body


def test_the_readiness_failure_is_logged_with_the_secret_removed(monkeypatch, caplog):
    from app.core import health

    class _BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception(f"could not connect to {DSN}"))

    caplog.set_level(logging.ERROR, logger=health.__name__)
    with pytest.raises(HTTPException):
        health.readiness(db=_BrokenSession())

    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "readiness check failed" in logged, "the cause still has to reach the operator"
    assert SECRET not in logged
    assert "crm_app:***@db.internal" in logged


@pytest.mark.parametrize(
    "text,secret",
    [
        (f"postgresql://user:{SECRET}@host:5432/db", SECRET),
        (f"redis://:{SECRET}@redis:6379/0", SECRET),
        (f"password={SECRET}", SECRET),
        (f"API_KEY: {SECRET}", SECRET),
        (f"Authorization: Bearer {SECRET}", SECRET),
        (f'{{"token": "{SECRET}"}}', SECRET),
    ],
)
def test_a_credential_is_removed_from_a_message(text, secret):
    assert secret not in redact_secrets(text)


def test_redaction_leaves_an_ordinary_message_alone():
    """
    Over-redacting makes a real failure unreadable, which is its own damage.
    """
    message = "could not connect to server: Connection refused at 10.0.0.5:5432"
    assert redact_secrets(message) == message


def test_redaction_truncates_before_it_redacts():
    """
    A password must not survive by being cut in half: the cut happens first, so
    a partial secret never appears either.
    """
    text = f"error: postgresql://user:{SECRET}@host/db " + "x" * 500
    out = redact_secrets(text, limit=60)
    assert len(out) <= 60
    assert SECRET not in out


# --- headers and the CORS default ------------------------------------------


@pytest.mark.asyncio
async def test_api_responses_carry_the_headers_that_need_no_server(client):
    """
    Type sniffing, framing and referrer are the API's own to refuse.

    HSTS and a content security policy belong to whatever terminates TLS and
    serves the frontend, so they are not pretended here.
    """
    res = await client.get("/ops/health")

    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["referrer-policy"] == "no-referrer"


def test_an_empty_cors_setting_in_production_allows_no_origin(monkeypatch):
    """
    The development fallback used to apply in production too.

    That made a missing setting fail open: the deployed API answered
    http://localhost:5173 with credentials, and that is an origin any program on
    an employee's machine can claim. In production an unset list now allows no
    cross-origin caller at all.
    """
    from app.main import cors_origins

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", [])
    assert cors_origins() == []


def test_the_development_fallback_still_applies_in_development(monkeypatch):
    from app.main import cors_origins

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", [])
    assert cors_origins() == ["http://localhost:5173"]


def test_a_wildcard_origin_refuses_to_start(monkeypatch):
    from app.main import cors_origins

    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", ["*"])
    with pytest.raises(RuntimeError):
        cors_origins()


# --- what an attacker leaves behind, and what the docs give away -------------


@pytest.mark.asyncio
async def test_a_failed_sign_in_is_logged_without_the_password(client, caplog):
    """
    A refused sign-in is something somebody may need to look at later: a spray,
    a leaked password being tried, an employee who has left. It has to be
    visible afterwards, with the account and the network but never the password
    and never whether the account exists.
    """
    import logging as _logging

    from app.authentication import router as auth_router

    caplog.set_level(_logging.WARNING, logger=auth_router.__name__)

    res = await client.post(
        "/v1/api/auth/token",
        data={"username": "nobody@example.com", "password": "guess-me-please"},
    )
    assert res.status_code == 401

    logged = "\n".join(record.getMessage() + str(getattr(record, "account", "")) for record in caplog.records)
    assert "failed sign-in" in logged
    assert "nobody@example.com" in logged, "the account that was tried has to be in the log"
    assert "guess-me-please" not in logged, "the password must never be logged"


def test_the_api_schema_is_not_published_in_production(monkeypatch):
    """
    The interactive docs are a map of every route, parameter and schema, served
    without authentication. Useful while building; a gift to anyone probing a
    live deployment.
    """
    from app.main import docs_enabled

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert docs_enabled() is False

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    assert docs_enabled() is True
