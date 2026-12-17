"""Print every mutating route the app serves, one per line.

Run it to refresh ops/mutating_routes.txt after adding or removing a write
route. The list is generated rather than written by hand for the same reason a
test is: a hand-written inventory of what the app can do drifts the moment a
route lands, and it drifts towards claiming less than the app does.

    python -m ops.gen_mutating_routes > ops/mutating_routes.txt
"""

import logging

# The app logs a startup warning on import; this module prints a file.
logging.disable(logging.WARNING)

from app.main import app  # noqa: E402

METHODS = ("post", "put", "patch", "delete")

HEADER = """# Every mutating route this app serves, generated from the OpenAPI spec.
# A route lands here by existing. Regenerate with:
#   python -m ops.gen_mutating_routes > ops/mutating_routes.txt
# The test beside this file fails when the app and this list disagree, so a
# new write route has to appear in a diff before it can be forgotten."""


def routes() -> list[str]:
    spec = app.openapi()
    found = []
    for path, operations in spec["paths"].items():
        for method in METHODS:
            if method in operations:
                found.append(f"{method.upper()} {path}")
    return sorted(found)


if __name__ == "__main__":
    print(HEADER)
    for line in routes():
        print(line)
