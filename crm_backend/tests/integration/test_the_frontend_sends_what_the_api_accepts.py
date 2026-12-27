# The frontend's request bodies, checked against the API's own schema
#
# The class: two sides of one contract, each tested against its own mock.
#
# The route inventory proves every control reaches an endpoint that exists. Nothing
# proved the body it sends is a body the endpoint accepts: the frontend is happy with
# a mocked axios, the backend is happy with a hand-written dict in a test, and a
# renamed field keeps both suites green until a real request 422s.
#
# So the backend's OpenAPI schema is the single source of truth, and
# crm_frontend/scripts/api-payloads.mjs contributes the other half: the literal bodies
# the frontend actually builds, read out of its own source with the TypeScript parser.
# A key the schema does not have is a rename on one side. A required key the literal
# does not send is a field the frontend forgot.
#
# What it cannot check, and says so: a body built from a variable or from component
# state has no keys to compare. The artifact counts those separately, and that count
# is what decides whether generated types are worth building.

import json
import re
from pathlib import Path

from app.main import app

BACKEND = Path(__file__).resolve().parents[2]
PAYLOADS = BACKEND.parent / "crm_frontend" / "docs" / "api-payloads.json"
API_PREFIX = "/v1/api"


def _shape(path: str) -> str:
    """A path with every parameter name blanked, because the two sides name them differently."""
    return re.sub(r"\{[^}]*\}", "{}", path)


def _deref(schema: dict, root: dict) -> dict:
    seen = 0
    while isinstance(schema, dict) and "$ref" in schema and seen < 10:
        name = schema["$ref"].split("/")[-1]
        schema = root.get("components", {}).get("schemas", {}).get(name, {})
        seen += 1
    return schema if isinstance(schema, dict) else {}


def _payloads() -> dict:
    assert PAYLOADS.exists(), (
        f"{PAYLOADS} is missing. It is generated from the frontend's own source by "
        "`node scripts/api-payloads.mjs` in crm_frontend, and it is committed."
    )
    return json.loads(PAYLOADS.read_text())


def _routes() -> dict:
    root = app.openapi()
    routes = {}
    for path, operations in root.get("paths", {}).items():
        for method, operation in operations.items():
            if method.upper() not in {"GET", "POST", "PATCH", "PUT", "DELETE"}:
                continue
            routes[(method.upper(), _shape(path))] = (operation, root)
    return routes


def test_every_literal_body_the_frontend_builds_fits_the_schema_for_its_route():
    """
    One assertion over every body the frontend writes by hand.

    The message names the file and the line, because the fix is on the frontend's side
    and a failing test that says only "some payload" is a test somebody deletes.
    """
    payloads = _payloads()
    routes = _routes()
    problems = []

    for call in payloads["calls"]:
        if call["kind"] not in {"literal", "incomplete"}:
            continue
        route = routes.get((call["method"], _shape(API_PREFIX + call["path"])))
        where = f"{call['file']}:{call['line']} {call['method']} {call['path']}"
        if route is None:
            problems.append(f"{where}: the backend serves no route for this")
            continue
        operation, root = route
        request = operation.get("requestBody") or {}
        content = request.get("content") or {}
        body = None
        for media in ("application/json", "application/x-www-form-urlencoded", "multipart/form-data"):
            if media in content:
                body = _deref(content[media].get("schema", {}), root)
                break
        if body is None:
            problems.append(f"{where}: the frontend sends a body and the route takes none")
            continue

        properties = set((body.get("properties") or {}).keys())
        unknown = sorted(set(call["keys"]) - properties)
        if unknown:
            problems.append(
                f"{where}: {', '.join(unknown)} is not a field this route accepts "
                f"(it accepts: {', '.join(sorted(properties)) or 'nothing'})"
            )
        if call["kind"] == "literal":
            missing = sorted(set(body.get("required") or []) - set(call["keys"]))
            if missing:
                problems.append(f"{where}: {', '.join(missing)} is required and not sent")

    assert not problems, "the frontend and the API disagree about these bodies:\n" + "\n".join(problems)


def test_the_payload_artifact_is_not_empty():
    """
    A check that passes because it found nothing to check is the defect this suite keeps
    finding. The artifact is committed, and a parser that silently stopped lifting
    bodies would leave every assertion above true and the seam unguarded.
    """
    payloads = _payloads()
    assert payloads["summary"]["literal"] >= 40, (
        "the payload parser found almost nothing, so the seam is unguarded: "
        f"{payloads['summary']}"
    )
    assert payloads["summary"]["calls"] > 100
