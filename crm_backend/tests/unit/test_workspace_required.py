# tests/unit/test_workspace_required.py
"""
A caller with no workspace gets an answer, never a quiet empty result.

Ten read routes used to answer `[]` (or a dict of zeros) when the caller had no
workspace, which reads as "this workspace has nothing in it" and is
indistinguishable from a real empty list. The state cannot actually occur -
`users.tenant_id` is NOT NULL, and `get_current_user` refuses a caller without a
workspace before any route body runs - so those branches were unreachable, and
they were removed rather than turned into a second error path nobody can test.

What is pinned here:
  1. the one place that answers is the auth dependency, with an explicit
     sentence;
  2. no module under app/api quietly returns an empty result for a caller with
     no workspace, so the pattern cannot come back.
"""

import ast
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.authentication import deps
from app.authentication.router import create_access_token
from app.models import User

API_DIR = Path(__file__).resolve().parents[2] / "app" / "api"


@pytest.mark.asyncio
async def test_a_caller_without_a_workspace_is_refused(monkeypatch):
    user = User(id=1, email="lonely@example.com", hashed_password="x", name="Lonely", tenant_id=None)

    monkeypatch.setattr(deps.database, "set_identity_lookup_mode", lambda db: None)
    from app.authentication import crud

    monkeypatch.setattr(crud, "get_user_by_email", lambda db, email: user)

    token = create_access_token({"sub": "lonely@example.com"})

    with pytest.raises(HTTPException) as raised:
        await deps.get_current_user(token=token, db=object())

    assert raised.value.status_code == 403
    assert "not attached to a workspace" in raised.value.detail


def _returns_empty_for_no_workspace(path: Path) -> list[str]:
    """Every `if not current_user.tenant_id: return []`-shaped branch in a module."""
    tree = ast.parse(path.read_text())
    offenders = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.If) or len(node.body) != 1:
            continue
        test = node.test
        # `not current_user.tenant_id`
        if not (
            isinstance(test, ast.UnaryOp)
            and isinstance(test.op, ast.Not)
            and isinstance(test.operand, ast.Attribute)
            and test.operand.attr == "tenant_id"
        ):
            continue
        body = node.body[0]
        if not isinstance(body, ast.Return) or body.value is None:
            continue
        value = body.value
        empty_list = isinstance(value, ast.List) and not value.elts
        empty_dict = isinstance(value, ast.Dict) and not value.keys
        if empty_list or empty_dict:
            offenders.append(f"{path.name}:{node.lineno}")
    return offenders


def test_no_route_answers_a_workspaceless_caller_with_an_empty_result():
    offenders = []
    for path in sorted(API_DIR.glob("*.py")):
        offenders.extend(_returns_empty_for_no_workspace(path))

    assert offenders == [], (
        "These routes answer a caller with no workspace with an empty result "
        "instead of an error: " + ", ".join(offenders)
    )


def test_the_detector_catches_the_pattern(tmp_path):
    """Without this, the guard above would pass on any codebase at all."""
    sample = tmp_path / "sample.py"
    sample.write_text(
        "def route(current_user):\n"
        "    if not current_user.tenant_id:\n"
        "        return []\n"
        "    return [1]\n"
    )

    assert _returns_empty_for_no_workspace(sample) == ["sample.py:2"]
