# tests/unit/test_every_module_and_public_function_is_documented.py
"""
The class this covers: **documentation that drifts while nobody is looking.**

The docstring pass read the backend file by file and found the same thing in
almost every one: a good module docstring at the top, and nothing at all on the
functions underneath it. That is worse than an empty file, because the top of
the file is confidently right about a module whose functions a reader still has
to reverse-engineer.

Fixing it once does not keep it fixed. The next function anybody adds is
undocumented unless something refuses it, and a rule nobody enforces is a
preference. So this test is the rule: a module without a module docstring, or a
public function without one, fails the run.

It is a ratchet, not a wall. There are 165 public functions and 19 modules
still bare on the day this landed, and failing every run until all of them are
written would make the guard the thing people turn off. The gaps that exist
today are recorded in docstring_baseline.json, and the two tests here hold the
line from both sides:

- a gap that is not in the baseline fails, so nothing new arrives undocumented;
- a baseline entry that is no longer a gap also fails, so the list has to be
  pruned as the batches land and cannot rot into a list of files that are fine.

The baseline shrinks to nothing when the pass is finished, and then the second
test has nothing to say.
"""

import ast
import json
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
APP = BACKEND / "app"
BASELINE = Path(__file__).with_name("docstring_baseline.json")


def gaps_in(tree: ast.Module) -> dict:
    """
    What a parsed module is missing: its own docstring, and its public functions'.

    Public means a name that does not start with an underscore, at module level
    and as a method on a public class. A dunder is not public and is skipped by
    the same rule.
    """
    missing = [
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not node.name.startswith("_")
        and not ast.get_docstring(node)
    ]
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            for member in node.body:
                if (
                    isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and not member.name.startswith("_")
                    and not ast.get_docstring(member)
                ):
                    missing.append(f"{node.name}.{member.name}")
    return {"module": not ast.get_docstring(tree), "functions": sorted(set(missing))}


def scan(root: Path) -> dict:
    """Every file under ``root`` that is missing something, keyed by its path."""
    found = {}
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text())
        missing = gaps_in(tree)
        if missing["module"] or missing["functions"]:
            found[str(path.relative_to(BACKEND))] = missing
    return found


def baseline() -> dict:
    return json.loads(BASELINE.read_text())


def test_no_new_undocumented_module_or_public_function():
    """Anything bare that is not already on the list stops the run."""
    recorded = baseline()
    new = {
        path: missing
        for path, missing in scan(APP).items()
        if path not in recorded
    }
    assert not new, (
        "these are not in docstring_baseline.json, so they arrived undocumented: "
        + json.dumps(new, indent=2)
    )

    grown = {
        path: sorted(set(missing["functions"]) - set(recorded[path]["functions"]))
        for path, missing in scan(APP).items()
        if path in recorded and missing["functions"] != recorded[path]["functions"]
    }
    grown = {path: names for path, names in grown.items() if names}
    assert not grown, (
        "these functions are new and undocumented in files the baseline already "
        "lists: " + json.dumps(grown, indent=2)
    )


def test_the_baseline_holds_nothing_that_is_now_documented():
    """
    The list has to shrink as the batches land.

    A baseline that is never pruned is a list of files somebody once thought
    were bad, and after a few months nobody can tell which entries are still
    true. So documenting a file means removing it here in the same commit.
    """
    recorded = baseline()
    current = scan(APP)
    stale = {}
    for path, missing in recorded.items():
        now = current.get(path)
        if now is None:
            stale[path] = "documented"
        elif now != missing:
            stale[path] = {"was": missing, "now": now}
    assert not stale, (
        "these are in docstring_baseline.json and are no longer gaps; take them "
        "out of the file in the same commit that documented them: "
        + json.dumps(stale, indent=2)
    )


def test_the_scan_finds_a_gap_when_there_is_one(tmp_path: Path):
    """The guard is only worth having if it can see a bare function."""
    module = tmp_path / "bare.py"
    module.write_text("def do_the_thing():\n    return 1\n")

    missing = gaps_in(ast.parse(module.read_text()))

    assert missing["module"] is True
    assert missing["functions"] == ["do_the_thing"]


def test_the_scan_accepts_a_documented_module(tmp_path: Path):
    """And if it flagged everything, the baseline would be the whole tree."""
    module = tmp_path / "documented.py"
    module.write_text(
        '"""What this module is for."""\n\n'
        "def do_the_thing():\n"
        '    """What the function does."""\n'
        "    return 1\n"
    )

    missing = gaps_in(ast.parse(module.read_text()))

    assert missing == {"module": False, "functions": []}
