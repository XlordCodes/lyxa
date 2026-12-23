"""Print every route the app serves with a write method, one per line.

The file this writes, ops/write_routes.txt, is the app's own route table: it is
built by walking app.routes - what is actually mounted - not by reading the
OpenAPI schema. The schema is a second, lossier view: a route declared with
include_in_schema=False is served exactly as before and disappears from the
schema, so a ledger built from the schema agrees with itself while the app
quietly grows a route. That is how this file was wrong the first time.

    python -m ops.gen_write_routes > ops/write_routes.txt

Three of these are POSTs that only read (ai/ask, imports/preview,
segments/preview). "Write method" is what the list is, and what it says; it is
not a claim that every route in it changes a row.
"""

import logging
import os

# The app logs a startup warning on import; this module prints a file.
# CRITICAL, not WARNING: the generators' output is a list of routes, and an
# error logged at import time - which is what the production CORS check does
# when no origin is configured - was printed into the file. A timestamped log
# line in a generated artifact makes it differ on every run, and the staleness
# check then refuses every push for a file nobody edited.
logging.disable(logging.CRITICAL)

# The table is the superset: every route the app can serve. Production hides
# four doors (/docs, /redoc, /openapi.json and the oauth2 redirect), and a table
# generated in the production posture would say this app does not serve them -
# which is a claim about the code, not about one deployment. Generated in
# development, so the table is the same file whoever runs it.
os.environ.setdefault("ENVIRONMENT", "development")

from app.main import app  # noqa: E402

WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")

HEADER = """# Every route this app serves with a write method, generated from app.routes -
# what is actually mounted, not from the OpenAPI schema, because a route can be
# served with include_in_schema=False and never appear in the schema.
# Regenerate with:
#   python -m ops.gen_write_routes > ops/write_routes.txt
# The test beside this file fails when the app and this list disagree, so a new
# route has to appear in a diff before it can be forgotten.
# Note: three of these are POSTs that only read (ai/ask, imports/preview,
# segments/preview). This is a list of routes with a write method."""


def served_routes(routes=None, prefix: str = "", seen=None):
    """Yield (route, method, full_path) for everything mounted, schema or not."""
    if seen is None:
        seen = set()
    if routes is None:
        routes = app.routes
    for route in routes:
        if id(route) in seen:
            continue
        seen.add(id(route))

        methods = getattr(route, "methods", None)
        if methods:
            for method in sorted(methods):
                if method in WRITE_METHODS:
                    yield route, method, prefix + route.path
            continue

        # FastAPI wraps an included router rather than flattening it, so the
        # sub-routes and the prefix it was included under live on the wrapper.
        # A Mount carries its own path instead of an include_context, and that
        # path is part of the URL: a POST inside a sub-app mounted at /mounted
        # is served at /mounted/hidden-in-sub, so dropping the mount prefix
        # would list a URL nobody can call - the same class of fact-about-a-
        # reading that this file exists to avoid.
        context = getattr(route, "include_context", None)
        child = (
            getattr(route, "original_router", None)
            or getattr(route, "router", None)
            or getattr(route, "app", None)
        )
        children = getattr(child, "routes", None) if child is not None else None
        if children:
            yield from served_routes(
                children,
                prefix
                + (getattr(route, "path", "") or "")
                + (getattr(context, "prefix", "") or ""),
                seen,
            )


def routes() -> list[str]:
    return sorted(f"{method} {path}" for _, method, path in served_routes())


if __name__ == "__main__":
    print(HEADER)
    for line in routes():
        print(line)
