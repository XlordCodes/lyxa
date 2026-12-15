import json
# tests/integration/test_slow_request_log.py
"""
A slow request has to be findable.

The middleware already logged every request with its duration, which means a
request that took four seconds looks exactly like the thousand that took twenty
milliseconds: same level, same shape, nothing to filter on. The checklist asks
for the threshold and for something to reach a person. This is the threshold
and the line; alerting on it is a rule in the log sink, which this test also
records so the line it matches is pinned.

Driven directly, with a fake clock and a fake downstream, so the test is about
the middleware's decision rather than about the machine's speed.
"""

import logging
from types import SimpleNamespace

import pytest
from starlette.requests import Request
from starlette.responses import Response

from app.core import middleware as middleware_module
from app.core.config import settings
from app.core.middleware import RequestContextMiddleware

pytestmark = pytest.mark.asyncio


def _request(path: str = "/v1/api/contacts", query: str = "") -> Request:
    raw = [(b"host", b"testserver")]
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "query_string": query.encode(),
        "headers": raw,
        "scheme": "http",
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 1234),
    }
    return Request(scope)


async def _run(monkeypatch, seconds: float, path: str = "/v1/api/contacts", query: str = ""):
    """
    One request through the middleware that takes `seconds` of fake time.

    The clock is patched rather than slept through: a test that slept for a
    second to prove a one-second threshold would be slow and would still only
    prove the machine was awake.
    """
    # Only this module's clock is replaced, and it keeps answering after the
    # first two reads: logging itself reads the clock, and a clock that ran out
    # would fail the test for a reason that has nothing to do with the code.
    readings = {"n": 0}

    def clock():
        readings["n"] += 1
        return 100.0 if readings["n"] == 1 else 100.0 + seconds

    monkeypatch.setattr(middleware_module, "time", SimpleNamespace(time=clock))

    app = RequestContextMiddleware(app=None)

    async def call_next(_request):
        return Response(status_code=200)

    return await app.dispatch(_request(path, query), call_next)


async def test_a_slow_request_is_logged_as_a_warning(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=middleware_module.__name__)
    slow = (settings.SLOW_REQUEST_MS + 500) / 1000

    await _run(monkeypatch, slow)

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1, f"a slow request has to stand out: {caplog.records}"
    record = warnings[0]
    assert record.getMessage() == "Slow request"

    # Asserted on the formatted line, not on the record. The record carries these
    # whatever the formatter does with them, which is how a slow-request warning
    # that printed only "Slow request" stayed green: the fields were on the
    # LogRecord and nowhere in the output.
    from app.core.logging import JsonFormatter

    printed = json.loads(JsonFormatter().format(record))
    assert printed["message"] == "Slow request"
    assert printed["duration_ms"] >= settings.SLOW_REQUEST_MS
    assert printed["path"] == "/v1/api/contacts"
    assert printed["method"] == "GET"
    assert printed["slow"] is True
    assert printed["slow_threshold_ms"] == settings.SLOW_REQUEST_MS


async def test_an_ordinary_request_stays_at_info(monkeypatch, caplog):
    """
    The threshold has to mean something, or every line is a warning and nobody
    reads any of them.
    """
    caplog.set_level(logging.INFO, logger=middleware_module.__name__)
    quick = max(0.0, (settings.SLOW_REQUEST_MS - 500) / 1000)

    await _run(monkeypatch, quick)

    assert not [r for r in caplog.records if r.levelno == logging.WARNING]
    infos = [r for r in caplog.records if r.levelno == logging.INFO]
    assert len(infos) == 1
    assert infos[0].getMessage() == "Handled request"
    assert infos[0].duration_ms < settings.SLOW_REQUEST_MS


async def test_the_slow_line_carries_no_query_string(monkeypatch, caplog):
    """
    A slow request is logged, not its contents.

    A search query can hold a customer's name or a phone number, and a log line
    that keeps it outlives the request that needed it.
    """
    caplog.set_level(logging.INFO, logger=middleware_module.__name__)

    await _run(
        monkeypatch,
        (settings.SLOW_REQUEST_MS + 500) / 1000,
        path="/v1/api/contacts",
        query="search=Asha+Rao&phone=%2B919400030001",
    )

    line = str([r for r in caplog.records if r.levelno == logging.WARNING][0].__dict__)
    assert "Asha" not in line, "the query string must not reach the log"
    assert "919400030001" not in line


def test_the_threshold_is_configurable_and_has_a_documented_default():
    """
    The threshold is a setting, so a deployment with a different idea of slow
    does not have to edit the middleware. It is in seconds of milliseconds, and
    the default is one second.
    """
    assert isinstance(settings.SLOW_REQUEST_MS, int)
    assert settings.SLOW_REQUEST_MS == 1000
