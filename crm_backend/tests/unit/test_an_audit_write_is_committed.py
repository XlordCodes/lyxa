# tests/unit/test_an_audit_write_is_committed.py
"""
A guard on the shape that made three features silently lossy.

get_db() closes the request session without committing, so anything written after
the last commit in a request is rolled back. An audit insert with no commit after
it in the same function is therefore decorative: the endpoint returns 200, the
change persists, and the trail is empty.

This walks the services and fails when a function logs an audit event and never
commits. It is a shape test, not a behaviour test - the behaviour tests that read
the audit table back for each entity are in tests/integration. This one exists so
the next service that forgets is caught without anybody remembering the rule.
"""

import ast
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[2] / "app" / "services"

#: The writer itself: it flushes and its caller commits. That is the rule, stated
#: once, in the one place allowed to break it.
EXEMPT = {"audit_service.py"}

#: Functions allowed to write an audit row without committing, each with the
#: reason it is not the lossy shape. Anything else has to commit.
ALLOWED = {
    ("deal_service.py", "_audit"): (
        "a helper whose callers commit straight after it; the public methods that "
        "call it are read back from the audit table in "
        "tests/integration/test_an_audit_row_survives_its_request.py"
    ),
    ("workflow_service.py", "process_invoice_payment"): (
        "not wired: the module's own docstring says nothing calls it, and it is "
        "queued to be removed or wired"
    ),
}


def _functions_missing_a_commit():
    missing = []
    for path in sorted(SERVICES.glob("*.py")):
        if path.name in EXEMPT:
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            calls = [
                n for n in ast.walk(node)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            ]
            logs = any(c.func.attr == "log_event" for c in calls)
            commits = any(c.func.attr == "commit" for c in calls)
            if logs and not commits and (path.name, node.name) not in ALLOWED:
                missing.append(f"{path.name}:{node.lineno} {node.name}")
    return missing


def test_every_audit_write_is_committed_by_the_function_that_writes_it():
    missing = _functions_missing_a_commit()
    assert not missing, (
        "these functions write an audit row and never commit, so the row is "
        "rolled back when the request ends: " + ", ".join(missing)
    )


# ---------------------------------------------------------------------------
# The same shape, mirrored: a commit that comes before the audit write.
#
# A function that commits and then logs leaves the row outside the transaction,
# so the row is inserted and never committed. DealService.create_deal did
# exactly that, and a deal created by hand wrote no Deal create row at all.
# The rule is about order, not presence: the last audit write in a function has
# to be followed by a commit.
# ---------------------------------------------------------------------------

#: Attribute calls that write an audit row.
AUDIT_CALLS = {"log_event", "_audit"}


def _functions_logging_after_the_last_commit():
    wrong_order = []
    for path in sorted(SERVICES.glob("*.py")):
        if path.name in EXEMPT:
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            calls = [
                n for n in ast.walk(node)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            ]
            commits = [c.lineno for c in calls if c.func.attr == "commit"]
            audits = [c.lineno for c in calls if c.func.attr in AUDIT_CALLS]
            if not commits or not audits:
                continue
            if max(audits) > max(commits):
                wrong_order.append(f"{path.name}:{node.lineno} {node.name}")
    return wrong_order


def test_no_function_writes_an_audit_row_after_its_last_commit():
    wrong_order = _functions_logging_after_the_last_commit()
    assert not wrong_order, (
        "these functions write an audit row after their last commit, so the row "
        "is inserted and never committed: " + ", ".join(wrong_order)
    )
