"""Two guards on the audit gap list in the integration suite.

The gap list in tests/integration/test_an_audit_row_survives_its_request.py
said, for Invoice, "no create route in this build". The route has existed the
whole time: POST /v1/api/finance/invoices, and the Create Invoice button on the
Finance screen calls it. An invoice created through it wrote no row in the
trail, and the sentence excused that. Nobody re-checked it because a written
reason reads like a decision.

So the reasons are no longer trusted as prose:

1. The list of mutating routes is generated from the app, and the committed
   copy has to match it. A route that lands or disappears shows up in a diff.
2. A reason may not claim that a route or a write path does not exist. That is
   the claim that goes stale, and the safe way to say the same thing is "not
   measured here yet", which stays true until somebody measures it.
"""

import importlib.util
import re
from pathlib import Path

import pytest

from ops.gen_mutating_routes import routes

REPO = Path(__file__).resolve().parents[2]
LEDGER = REPO / "ops" / "mutating_routes.txt"
GAP_LIST = (
    REPO / "tests" / "integration" / "test_an_audit_row_survives_its_request.py"
)

#: Phrases that assert the app cannot do something. Each of these is a claim
#: about the route table, and the route table is the thing that moves.
ABSENCE_CLAIMS = [
    r"\bno create route\b",
    r"\bno create path\b",
    r"\bno write path\b",
    r"\bnot wired\b",
    r"\bno API write\b",
    r"\bno route\b",
]


def _gap_list():
    spec = importlib.util.spec_from_file_location("_audit_gap_list", GAP_LIST)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _committed_routes() -> list[str]:
    lines = LEDGER.read_text().splitlines()
    return sorted(line for line in lines if line and not line.startswith("#"))


def test_the_committed_route_list_is_the_apps_own_route_list():
    committed = _committed_routes()
    served = routes()

    missing_from_list = sorted(set(served) - set(committed))
    no_longer_served = sorted(set(committed) - set(served))

    assert not missing_from_list, (
        "the app serves write routes the committed list does not have: "
        f"{missing_from_list}. Run python -m ops.gen_mutating_routes > "
        "ops/mutating_routes.txt and look at the diff."
    )
    assert not no_longer_served, (
        "the committed list has routes the app no longer serves: "
        f"{no_longer_served}. Regenerate the list."
    )


def test_every_write_route_in_the_list_is_reachable_in_the_spec():
    spec_routes = set(routes())
    for line in _committed_routes():
        assert line in spec_routes, f"{line} is in the list but not in the app"


@pytest.mark.parametrize("reason_name", ["NOT_MEASURED"])
def test_no_gap_reason_claims_the_app_cannot_do_something(reason_name):
    reasons = getattr(_gap_list(), reason_name)
    offenders = []
    for entity, reason in reasons.items():
        for pattern in ABSENCE_CLAIMS:
            match = re.search(pattern, reason, flags=re.IGNORECASE)
            if match:
                offenders.append((entity, match.group(0), reason))

    assert not offenders, (
        "a gap reason claims the app cannot do something, and that claim goes "
        "stale as soon as a route lands: "
        + "; ".join(f"{entity}: {phrase!r} in {reason!r}" for entity, phrase, reason in offenders)
        + ". Say 'not measured here yet' instead, and check the route table."
    )


def test_the_gap_list_names_only_entities_the_trail_actually_uses():
    """A reason for an entity nothing writes is a line nobody can act on."""
    gap_list = _gap_list()
    known = set(gap_list.NOT_MEASURED) | set(gap_list.WRITE_PATHS)
    assert known, "the gap list is empty, which cannot be right"
    source = "\n".join(
        path.read_text(errors="ignore")
        for path in (REPO / "app").rglob("*.py")
    )
    for entity in sorted(known):
        if entity == "user (lowercase)":
            continue
        assert f'"{entity}"' in source, (
            f"{entity} has a gap reason but no code writes that entity string"
        )
