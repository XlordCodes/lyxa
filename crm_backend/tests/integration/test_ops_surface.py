# tests/integration/test_ops_surface.py
"""
What the service tells the internet about itself.

A tenant is not the operator. Nothing a tenant can reach should describe the
machinery - the deployed version, the route inventory, the traffic across other
workspaces - and the probes a load balancer needs must still answer without a
tenant token.

The readiness probe is the one that matters most: it used to answer "ready"
without touching the database, so a pod with no database looked healthy.
"""

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.metrics.prometheus import TOKEN_HEADER, metrics_allowed


@pytest.mark.asyncio
async def test_liveness_answers_without_a_version(client: AsyncClient):
    """A liveness probe says the process is up. It does not say which build."""
    answer = await client.get("/ops/health")
    assert answer.status_code == 200
    assert answer.json() == {"status": "alive"}


@pytest.mark.asyncio
async def test_readiness_checks_the_database(client: AsyncClient):
    """Ready means the database answered, not that the process is running."""
    answer = await client.get("/ops/ready")
    assert answer.status_code == 200
    assert answer.json() == {"status": "ready"}


@pytest.mark.asyncio
async def test_readiness_says_503_when_the_database_is_gone(client: AsyncClient, monkeypatch):
    """
    A pod that cannot reach its database must stop taking traffic.

    The old stub answered 200 here, which is how a broken pod stays in the load
    balancer's rotation.
    """
    from sqlalchemy.exc import OperationalError

    from app.database import get_db

    def _broken():
        class _Session:
            def execute(self, *args, **kwargs):
                raise OperationalError("SELECT 1", {}, Exception("connection refused"))

        yield _Session()

    from app.main import app as fastapi_app

    fastapi_app.dependency_overrides[get_db] = _broken
    try:
        answer = await client.get("/ops/ready")
    finally:
        fastapi_app.dependency_overrides.pop(get_db, None)

    assert answer.status_code == 503
    # The body does not quote the driver's message, which can carry the URL.
    assert "connection refused" not in answer.text


@pytest.mark.asyncio
async def test_the_scrape_needs_the_ops_token(client: AsyncClient, monkeypatch):
    """A tenant cannot read the service's route inventory and traffic."""
    monkeypatch.setattr(settings, "OPS_METRICS_TOKEN", "ops-secret")

    refused = await client.get("/metrics")
    assert refused.status_code == 401

    allowed = await client.get("/metrics", headers={TOKEN_HEADER: "ops-secret"})
    assert allowed.status_code == 200
    assert "http_requests_total" in allowed.text or "python_info" in allowed.text


@pytest.mark.asyncio
async def test_production_without_a_token_refuses_rather_than_publishing(
    client: AsyncClient, monkeypatch
):
    """A missing setting closes the door instead of opening it."""
    monkeypatch.setattr(settings, "OPS_METRICS_TOKEN", None)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    answer = await client.get("/metrics")
    assert answer.status_code == 401


def test_development_without_a_token_still_scrapes(monkeypatch):
    """A local scrape needs no ceremony; only production demands the token."""
    monkeypatch.setattr(settings, "OPS_METRICS_TOKEN", None)
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")

    class _Request:
        headers = {}

    assert metrics_allowed(_Request()) is True
