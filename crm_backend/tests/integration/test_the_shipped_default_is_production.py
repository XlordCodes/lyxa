# The shipped default is production
#
# The class: **a posture that depends on a setting nobody sets.**
#
# The doors were closed when ENVIRONMENT said production, and open when it said
# nothing. The Dockerfile and docker-compose.prod.yml set nothing, so the build
# this product actually ships answered /docs, /openapi.json and /metrics
# anonymously, allowed a development CORS origin, and served /ops/limits to
# anyone who asked. The red team proved it on one build with the variable unset.
#
# So production is the default and development is what a deployment opts into.
# These tests hold that: unset behaves like production, and the files that ship
# say so out loud rather than relying on the default.

from pathlib import Path

import pytest

from app.core.config import is_production, settings

pytestmark = pytest.mark.asyncio

BACKEND = Path(__file__).resolve().parents[2]


def test_unset_is_production(monkeypatch):
    for value in (None, "", "   "):
        monkeypatch.setattr(settings, "ENVIRONMENT", value)
        assert is_production() is True, repr(value)


def test_development_and_staging_are_not(monkeypatch):
    for value in ("development", "dev", "staging", "test"):
        monkeypatch.setattr(settings, "ENVIRONMENT", value)
        assert is_production() is False, repr(value)


def test_the_default_in_the_settings_is_production():
    from app.core.config import Settings

    assert Settings.model_fields["ENVIRONMENT"].default == "production"


def test_an_unset_environment_serves_no_docs_and_no_schema(monkeypatch):
    from app.main import docs_enabled

    monkeypatch.setattr(settings, "ENVIRONMENT", None)
    assert docs_enabled() is False


def test_an_unset_environment_keeps_the_development_cors_origin_out(monkeypatch):
    from app.main import cors_origins

    monkeypatch.setattr(settings, "ENVIRONMENT", None)
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", [])
    assert cors_origins() == [], "an unset environment must not allow localhost:5173"


async def test_an_unset_environment_refuses_the_metrics_scrape(client, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", None)
    monkeypatch.setattr(settings, "OPS_METRICS_TOKEN", None)
    answer = await client.get("/metrics")
    assert answer.status_code == 401, answer.text


async def test_an_unset_environment_refuses_the_ops_limits_report(client, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", None)
    monkeypatch.setattr(settings, "OPS_METRICS_TOKEN", None)
    answer = await client.get("/ops/limits")
    assert answer.status_code == 401, answer.text


async def test_development_still_serves_the_ops_limits_report(client, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "OPS_METRICS_TOKEN", None)
    answer = await client.get("/ops/limits")
    assert answer.status_code == 200, answer.text


def test_the_image_and_the_production_compose_say_production_out_loud():
    """
    A default is a fallback, not a decision. The files that deploy this product
    name the environment, so a change to the default cannot quietly change what
    a live deployment serves.
    """
    dockerfile = (BACKEND / "Dockerfile").read_text()
    assert "ENVIRONMENT=production" in dockerfile, "the image must name its environment"

    compose = (BACKEND / "docker-compose.prod.yml").read_text()
    assert "ENVIRONMENT" in compose, "the production compose must set the environment"
