# app/metrics/prometheus.py
"""
The scrape endpoint, behind an ops token.

Instrumentation is not app information a tenant should be able to read: the
metric labels name every route the service has, including the ones a viewer is
refused, and the totals are the whole service's traffic rather than one
workspace's. So the scrape is served by our own route with a token check, not
by the instrumentator's open ``/metrics``.
"""

import hmac
import logging

from fastapi import Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from prometheus_fastapi_instrumentator import Instrumentator

from app.core.config import is_production, settings

logger = logging.getLogger(__name__)

TOKEN_HEADER = "x-ops-token"


def _is_production() -> bool:
    return is_production()


def ops_token_ok(request: Request) -> bool:
    """
    Whether this caller carries the ops token.

    One check for both ops doors - the metrics scrape and the limits report -
    because a token that opens one and not the other is two rules with one name.
    With no token configured, production refuses and development allows.
    """
    expected = settings.OPS_METRICS_TOKEN
    if not expected:
        return not is_production()
    provided = request.headers.get(TOKEN_HEADER, "")
    return hmac.compare_digest(provided, expected)


def metrics_allowed(request: Request) -> bool:
    """
    Whether this caller may scrape.

    A configured token is required and compared in constant time. Without one,
    development answers so a local scrape works, and production refuses: a
    missing setting must close the door, not open it.
    """
    return ops_token_ok(request)


def init_metrics(app):
    """
    Record every request, and serve the scrape behind the token.
    """
    Instrumentator().instrument(app)

    @app.get("/metrics", include_in_schema=False)
    def metrics(request: Request):
        if not metrics_allowed(request):
            logger.warning("metrics scrape refused: no valid ops token")
            return Response(status_code=401, content=b"unauthorized")
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
