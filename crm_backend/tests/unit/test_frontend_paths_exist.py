"""
Every path the frontend calls is a path the server serves.

The class this guards: a client that calls an endpoint that is not there. Sending
an email from a lead posted to /send-email while the emailer router is mounted at
/email/send-email, so the request 404'd and the screen showed a generic failure
while the server was fine. No test covered it, because the frontend tests stub the
API and the backend tests never look at what the client asks for.

Read from the source on both sides: the paths out of the frontend's api calls, the
route table out of the app. A path added on one side only fails here.
"""
import re
from pathlib import Path

import pytest

from tests.route_table import app_routes

FRONTEND_SRC = Path(__file__).resolve().parents[3] / "crm_frontend" / "src"

CALL = re.compile(r"""api\.(get|post|put|patch|delete)\s*(?:<[^>]*>)?\(\s*[`'"]([^`'"]+)""")

#: Paths that are not this API: absolute URLs and anything the client fetches
#: from somewhere else.
EXTERNAL = ("http://", "https://")


def _frontend_calls():
    calls = set()
    if not FRONTEND_SRC.exists():
        return calls
    for path in FRONTEND_SRC.rglob("*.ts*"):
        if "node_modules" in str(path):
            continue
        for method, url in CALL.findall(path.read_text(errors="ignore")):
            if url.startswith(EXTERNAL):
                continue
            # ${...} is a path parameter: compare it as one segment.
            # A template after a slash is a path parameter; one that follows a
            # word is a query string or a suffix, and the path stops before it.
            url = re.sub(r"(?<!/)\$\{[^}]*\}.*$", "", url)
            normalised = re.sub(r"\$\{[^}]*\}", "{}", url.split("?")[0])
            calls.add((method.upper(), normalised))
    return calls


def _server_routes():
    routes = set()
    for path, route in app_routes():
        methods = getattr(route, "methods", None)
        if not path or not methods:
            continue
        # The API is mounted under /v1/api; the client writes paths relative to it.
        for prefix in ("/v1/api", ""):
            if prefix and path.startswith(prefix):
                relative = path[len(prefix):] or "/"
                for method in methods:
                    if method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                        routes.add((method, relative))
            elif not prefix:
                for method in methods:
                    if method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                        routes.add((method, path))
    return routes


def _matches(call, routes):
    method, url = call
    segments = [s for s in url.split("/") if s != ""]
    for route_method, route_path in routes:
        if route_method != method:
            continue
        route_segments = [s for s in route_path.split("/") if s != ""]
        if len(route_segments) != len(segments):
            continue
        ok = True
        for want, have in zip(segments, route_segments):
            if want == "{}" or (have.startswith("{") and have.endswith("}")):
                continue
            if want != have:
                ok = False
                break
        if ok:
            return True
    return False


def test_every_path_the_frontend_calls_is_served():
    routes = _server_routes()
    missing = sorted(call for call in _frontend_calls() if not _matches(call, routes))
    assert missing == [], (
        "the frontend calls paths the server does not serve. This is the class that "
        "made sending email from a lead 404 while every test passed:\n  "
        + "\n  ".join(f"{m} {p}" for m, p in missing)
    )


def test_the_sweep_found_calls_to_check():
    """A sweep that reads nothing passes for the wrong reason."""
    calls = _frontend_calls()
    assert len(calls) > 20, f"only {len(calls)} frontend calls were found; the reader is broken"
