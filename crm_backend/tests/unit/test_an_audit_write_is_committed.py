# tests/unit/test_an_audit_write_is_committed.py
"""
A guard on the shape that made three features silently lossy.

get_db() closes the request session without committing, so anything written after
the last commit in a request is rolled back. An audit insert with no commit after
it in the same function is therefore decorative: the endpoint returns 200, the
change persists, and the trail is empty.

This walks the services and fails when a function writes an audit row and either
never commits or commits before the row. It is a shape test, not a behaviour
test - the behaviour tests that read the audit table back for each entity are in
tests/integration. This one exists so the next service that forgets is caught
without anybody remembering the rule.

What it looks at
    An audit write is a call to AuditService.log_event or to AuditRepo.add_log.
    Both are legitimate; writing through the repo was invisible to the first
    version of this guard. "Commits" means a call to .commit() made by this
    function itself, not one made inside a nested def - that commit runs when
    the nested function is called, which the function that wrote the row may
    never do.

What it cannot see, and does not claim to
    - A commit that cannot execute on the same path as the audit write, for
      example an audit inside `if flag:` and the only commit inside `else:`.
      Line order says the commit comes later; the branch says it never runs.
      Catching that needs the conditions, not the order.
    - A commit made by a caller. deal_service._audit is allowlisted for exactly
      this reason, and its callers are read back from the audit table in
      tests/integration/test_an_audit_row_survives_its_request.py. A new
      allowlisted helper is a new promise that somebody measures it.
    - A commit made by a helper this function calls, such as `self._commit()`.
      That is a legitimate shape and the guard reports it as missing, because
      following one call deeper needs a call graph and this is a shape test.
      The refactor that extracts a commit helper is exactly the one somebody
      does next, so the false alarm is pinned by a test below: when it fires,
      the answer is a reason in the docstring or a real change, never a silent
      entry in the allowlist.
    - An audit row built by hand and added with db.add() directly, which is not
      an attribute call on a service or repo object at all.
    - A row written in a helper and committed by nobody, when the helper is
      itself allowlisted by mistake.

The allowlist is the pressure point: every entry is a shape this guard has
agreed not to check, so it stays short and each entry says why. The two entries
below are the only ones that have survived review, and a test pins them.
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

#: Attribute calls that write an audit row. log_event is the service, add_log is
#: the repo underneath it; both are used in the codebase and both count.
AUDIT_CALLS = {"log_event", "add_log", "_audit"}


def _own_calls(node: ast.AST) -> list[ast.Call]:
    """Calls made by this function, not by functions defined inside it."""
    found = []
    stack = list(ast.iter_child_nodes(node))
    while stack:
        current = stack.pop()
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(current, ast.Call) and isinstance(current.func, ast.Attribute):
            found.append(current)
        stack.extend(ast.iter_child_nodes(current))
    return found


def _missing_commits_in(source: str, filename: str = "<synthetic>") -> list[str]:
    missing = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        calls = _own_calls(node)
        logs = any(c.func.attr in AUDIT_CALLS for c in calls)
        commits = any(c.func.attr == "commit" for c in calls)
        if logs and not commits and (filename, node.name) not in ALLOWED:
            missing.append(f"{filename}:{node.lineno} {node.name}")
    return missing


def _logging_after_the_last_commit_in(source: str, filename="<synthetic>") -> list[str]:
    wrong_order = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        calls = _own_calls(node)
        commits = [c.lineno for c in calls if c.func.attr == "commit"]
        audits = [c.lineno for c in calls if c.func.attr in AUDIT_CALLS]
        if not commits or not audits:
            continue
        if max(audits) > max(commits):
            wrong_order.append(f"{filename}:{node.lineno} {node.name}")
    return wrong_order


def _functions_missing_a_commit():
    missing = []
    for path in sorted(SERVICES.glob("*.py")):
        if path.name in EXEMPT:
            continue
        missing.extend(_missing_commits_in(path.read_text(), path.name))
    return missing


def _functions_logging_after_the_last_commit():
    wrong_order = []
    for path in sorted(SERVICES.glob("*.py")):
        if path.name in EXEMPT:
            continue
        wrong_order.extend(
            _logging_after_the_last_commit_in(path.read_text(), path.name)
        )
    return wrong_order


def test_every_audit_write_is_committed_by_the_function_that_writes_it():
    missing = _functions_missing_a_commit()
    assert not missing, (
        "these functions write an audit row and never commit, so the row is "
        "rolled back when the request ends: " + ", ".join(missing)
    )


def test_no_function_writes_an_audit_row_after_its_last_commit():
    wrong_order = _functions_logging_after_the_last_commit()
    assert not wrong_order, (
        "these functions write an audit row after their last commit, so the row "
        "is inserted and never committed: " + ", ".join(wrong_order)
    )


# ---------------------------------------------------------------------------
# The guard's own shapes, pinned so nobody widens it by accident.
# ---------------------------------------------------------------------------

def test_writing_through_the_repo_counts_as_an_audit_write():
    """add_log is legitimate and was invisible to the first version."""
    source = """
def create_thing(self, thing):
    AuditRepo(self.db).add_log(row)
"""
    assert _missing_commits_in(source) == ["<synthetic>:2 create_thing"]


def test_a_commit_inside_a_nested_function_does_not_count():
    """The nested def may never be called, so its commit commits nothing here."""
    source = """
def create_thing(self, thing):
    AuditService(self.db).log_event(entity="Thing")
    def later():
        self.db.commit()
    return later
"""
    assert _missing_commits_in(source) == ["<synthetic>:2 create_thing"]


def test_a_commit_in_the_same_function_does_count():
    source = """
def create_thing(self, thing):
    AuditService(self.db).log_event(entity="Thing")
    self.db.commit()
"""
    assert _missing_commits_in(source) == []
    assert _logging_after_the_last_commit_in(source) == []


def test_an_audit_inside_a_nested_function_is_that_functions_row():
    """A helper writes the row; the helper is the function held to the rule."""
    source = """
def _audit(self, thing):
    AuditService(self.db).log_event(entity="Thing")

def create_thing(self, thing):
    self._audit(thing)
    self.db.commit()
"""
    assert _missing_commits_in(source) == ["<synthetic>:2 _audit"]


def test_a_commit_made_by_a_called_helper_is_flagged_and_known():
    """A documented false alarm, pinned so it is a decision and not a surprise.

    Extracting `self._commit()` is a reasonable refactor. The guard cannot see
    through the call, so it reports the function; the fix is to notice this
    test and either inline the commit or state the shape here on purpose.
    """
    source = """
def _commit(self):
    self.db.commit()

def create_thing(self, thing):
    AuditService(self.db).log_event(entity="Thing")
    self._commit()
"""
    assert _missing_commits_in(source) == ["<synthetic>:5 create_thing"], (
        "the guard no longer flags a commit made by a called helper; if that is "
        "deliberate, the docstring and this test both need to say so"
    )


def test_the_allowlist_is_exactly_the_shapes_that_survived_review():
    assert set(ALLOWED) == {
        ("deal_service.py", "_audit"),
        ("workflow_service.py", "process_invoice_payment"),
    }, (
        "the allowlist grew or shrank; each entry is a shape the guard has "
        "agreed not to check, so it needs a reason and a test that measures it"
    )
    for (filename, function), reason in ALLOWED.items():
        assert reason.strip(), f"{filename}:{function} is allowlisted with no reason"
