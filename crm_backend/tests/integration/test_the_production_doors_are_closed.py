# tests/integration/test_the_production_doors_are_closed.py
"""
The class this covers: **a posture that depends on one setting, with nothing
proving the setting closes anything.**

The red team's third finding was that production posture depended on
`ENVIRONMENT` and that the defaults were permissive: the interactive docs, the
schema and the metrics scrape were anonymous, the development CORS origin was
allowed by default, and a provider's own error text came back to tenants.

Two of those already had their fix and their test - the CORS default and the
metrics token are covered in `test_transport_hardening.py` and
`test_ops_surface.py`. The docs were closed in code and nothing proved it, so
one edit to `docs_enabled` could open the whole route map on a live deployment
and every test would still pass.

This is the test for that door, plus the metrics door restated in the same
place so the three can be read together.
"""

import pytest

from app.core.config import settings
from app.metrics.prometheus import TOKEN_HEADER, metrics_allowed

PRODUCTION = ("production", "prod")


@pytest.fixture
def as_production(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    return settings


def test_the_docs_and_the_schema_are_off_in_production(as_production):
    """
    `/docs` is a map of every route, every parameter and every schema, served
    without authentication. On a live deployment that is a gift to whoever is
    probing it, so production turns it off.
    """
    from app.main import docs_enabled

    assert docs_enabled() is False
    # `prod` is the other spelling a deployment uses, and it has to close the
    # same door: a typo in one variable must not open the map.
    as_production.ENVIRONMENT = "prod"
    assert docs_enabled() is False


def test_the_docs_are_on_where_somebody_asked_for_development(monkeypatch):
    """
    Development keeps them: they are the reason a person can use the API at all.

    Unset is not development any more. It used to be, and that is how a
    deployment that never set the variable served the route map on a live
    address; unset now reads as production, and the closed door is the one you
    get by not deciding.
    """
    from app.main import docs_enabled

    for environment in ("development", "staging"):
        monkeypatch.setattr(settings, "ENVIRONMENT", environment)
        assert docs_enabled() is True, environment

    for environment in ("", None):
        monkeypatch.setattr(settings, "ENVIRONMENT", environment)
        assert docs_enabled() is False, environment


def test_the_app_serves_the_schema_only_when_the_docs_are_on():
    """
    The wiring, not just the rule: the application's own `openapi_url` follows
    `docs_enabled()`. A rule nobody wires up is a comment.
    """
    from app.main import app, docs_enabled

    if docs_enabled():
        assert app.openapi_url == "/openapi.json"
    else:
        assert app.openapi_url is None


def test_the_metrics_scrape_is_refused_in_production_without_a_token(as_production):
    """
    Restated here so the three doors are read together: a missing ops token
    closes the scrape in production rather than opening it.
    """
    from app.metrics import prometheus

    as_production.OPS_METRICS_TOKEN = None

    class _Request:
        headers = {}

    assert metrics_allowed(_Request()) is False

    class _WithToken:
        headers = {TOKEN_HEADER: "a-token"}

    as_production.OPS_METRICS_TOKEN = "a-token"
    assert metrics_allowed(_WithToken()) is True
    assert prometheus is not None
