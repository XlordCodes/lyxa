# tests/unit/test_refusals_are_refusals.py
"""
A refusal raised inside the product reaches the person as a 4xx with its sentence.

The failure this is written against: attaching a document to an invoice this
workspace issued raised a bare ValueError in finance_service, nothing caught it,
and the request answered 500 - "something went wrong on our side" - for a rule
the product had already written a clear sentence about. The sentence existed; it
just never arrived.

The class rule: a service or repository refuses with Refusal, not with a bare
ValueError. Refusal is a ValueError subclass, so every route that already catches
ValueError to choose its own status keeps working, and anything that escapes is
answered with its own sentence instead of a 500.

This is a static check on purpose: it fails when somebody adds the next bare
ValueError, before anybody has to click the route to find out.
"""

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2] / "app"

#: A field validator raises ValueError for pydantic to collect. That is how field
#: validation works, it never reaches the edge as a refusal, and converting it
#: would break the 422 that tells the form which field is wrong.
VALIDATOR_DECORATORS = {"validator", "field_validator", "model_validator", "root_validator"}


def _modules():
    for path in ROOT.rglob("*.py"):
        yield path


def _is_validator(node) -> bool:
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        name = getattr(target, "id", None) or getattr(target, "attr", None)
        if name in VALIDATOR_DECORATORS:
            return True
    return False


def _validator_lines(tree) -> set:
    """Every line inside a validator function, which is exempt."""
    lines = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_validator(node):
            lines.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return lines


def test_no_service_or_repo_refuses_with_a_bare_value_error():
    offenders = []
    for path in _modules():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        exempt = _validator_lines(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Raise) or node.exc is None:
                continue
            if node.lineno in exempt:
                continue
            call = node.exc
            if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "ValueError":
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")

    assert not offenders, (
        "these raise a bare ValueError, which reaches the person as a 500 instead "
        "of its own sentence. Raise Refusal (app.core.errors) instead:\n  "
        + "\n  ".join(sorted(offenders))
    )
