# tests/unit/test_no_branch_returns_the_same_thing_either_way.py
"""
The class this covers: **a branch whose two paths do the same thing.**

``automations._contact_id`` read a lead's customer and then returned the same
expression for anything else. It worked, and that is the problem: a condition that
does not change the answer tells the next reader that leads and deals are handled
differently there, and they are not. Somebody adds a third kind of subject, copies
the shape because it looks deliberate, and the branch grows without ever meaning
anything.

A test cannot catch this by behaviour, because there is no behaviour to catch -
both paths are identical, so every input gives the same answer before and after.
So this one reads the source: no function may branch and then return the same
thing either way, or branch and return the same thing as the statement after it.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"


def _both_return_the_same(first: ast.stmt, second: ast.stmt) -> bool:
    """Whether two statements are both returns of the same expression."""
    if not (isinstance(first, ast.Return) and isinstance(second, ast.Return)):
        return False
    if first.value is None or second.value is None:
        return False
    return ast.dump(first.value) == ast.dump(second.value)


def same_answer_branches(function) -> list:
    """
    The line numbers in a function where a branch changes nothing.

    Two shapes: ``if cond: return X`` followed by ``return X``, and
    ``if cond: return X else: return X``. An ``elif`` chain is left alone, since
    each arm there is a different question.
    """
    found = []
    statements = function.body
    for index, statement in enumerate(statements):
        if not isinstance(statement, ast.If) or len(statement.body) != 1:
            continue
        if statement.orelse:
            if len(statement.orelse) == 1 and _both_return_the_same(
                statement.body[0], statement.orelse[0]
            ):
                found.append(statement.lineno)
            continue
        following = statements[index + 1] if index + 1 < len(statements) else None
        if following is not None and _both_return_the_same(statement.body[0], following):
            found.append(statement.lineno)
    return found


def test_no_function_branches_on_something_it_then_ignores():
    """A branch that does not change the answer is a claim the code does not honour."""
    offenders = []
    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for line in same_answer_branches(node):
                offenders.append(f"{path.relative_to(APP.parent)}:{line} in {node.name}()")

    assert not offenders, (
        "these branch and then return the same thing either way, so the condition "
        "is either a leftover or a mistake: " + ", ".join(offenders)
    )


def test_the_check_sees_a_branch_that_answers_the_same_way(tmp_path):
    """The check is only worth having if it can see one, in both shapes."""
    module = ast.parse(
        "def after_the_branch(subject):\n"
        "    if isinstance(subject, int):\n"
        "        return getattr(subject, 'id', None)\n"
        "    return getattr(subject, 'id', None)\n"
        "\n"
        "def both_arms(subject):\n"
        "    if isinstance(subject, int):\n"
        "        return getattr(subject, 'id', None)\n"
        "    else:\n"
        "        return getattr(subject, 'id', None)\n"
        "\n"
        "def a_real_branch(subject):\n"
        "    if isinstance(subject, int):\n"
        "        return 'number'\n"
        "    return 'other'\n"
    )
    found = {}
    for node in ast.walk(module):
        if isinstance(node, ast.FunctionDef):
            found[node.name] = same_answer_branches(node)

    assert found["after_the_branch"] == [2]
    assert found["both_arms"] == [7]
    assert found["a_real_branch"] == []
