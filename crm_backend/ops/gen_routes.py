"""Print every route the app serves, whatever its method, one per line.

ops/write_routes.txt is the write half and exists to catch a new mutating
route. The action inventory needs the whole table: a button that calls a GET
has an endpoint too, and "this action reaches no route the backend serves" is
only answerable against every route, not just the writes.

Same source as its sibling - app.routes, what is actually mounted - for the
same reason: a route served with include_in_schema=False is served exactly as
before and would vanish from a schema-built list.

    python -m ops.gen_routes > ops/all_routes.txt
"""

import logging
import os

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

ALL_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")


def served_routes(routes=None, prefix: str = "", seen=None):
    """
    Yield (method, full_path) for everything mounted, whatever its method.

    Its own walk rather than the one in gen_write_routes: that one yields write
    methods only, and reusing it here listed a route table with every GET
    missing - which made this file claim the app did not serve
    /exports/jobs/{id} while the app served it, the same "fact about a reading"
    both files exist to avoid.
    """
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
                if method in ALL_METHODS:
                    yield method, prefix + route.path
            continue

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

HEADER = """# Every route this app serves, any method, generated from app.routes - what is
# actually mounted, not from the OpenAPI schema.
# Regenerate with:
#   python -m ops.gen_routes > ops/all_routes.txt
# The test beside this file fails when the app and this list disagree."""


def all_routes() -> list[str]:
    return sorted({f"{method} {path}" for method, path in served_routes()})


if __name__ == "__main__":
    print(HEADER)
    for line in all_routes():
        print(line)
