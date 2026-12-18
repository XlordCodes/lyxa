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

logging.disable(logging.WARNING)

from ops.gen_write_routes import served_routes  # noqa: E402


ALL_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")

HEADER = """# Every route this app serves, any method, generated from app.routes - what is
# actually mounted, not from the OpenAPI schema.
# Regenerate with:
#   python -m ops.gen_routes > ops/all_routes.txt
# The test beside this file fails when the app and this list disagree."""


def all_routes() -> list[str]:
    from app.main import app  # noqa: F401  imported for served_routes()

    out = set()
    for route, method, path in served_routes():
        if method in ALL_METHODS:
            out.add(f"{method} {path}")
    return sorted(out)


if __name__ == "__main__":
    print(HEADER)
    for line in all_routes():
        print(line)
