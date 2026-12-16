# tests/integration/test_role_matrix.py
"""
The role matrix: what each role is actually allowed to do, per route.

Every route declares its role with a RoleChecker, so the rule the code intends
is already written down in the route table. This test reads that declaration,
then calls the route as a viewer and as a member of the same workspace and
records the status each one gets.

A route that answers 2xx to a role its own declaration excludes is a finding:
either the dependency is not doing its job, or a handler reaches around it. The
same file writes docs/role-matrix.md, so the written matrix the audit asks for
cannot drift from the routes it describes - a new route makes the committed
document stale, and the last test here fails until it is regenerated.
"""

import os
from pathlib import Path

import pytest
from httpx import AsyncClient

from tests.conftest import confirmed
from tests.integration.test_tenant_sweep import (
    BODY_FOR,
    QUERY_FOR,
    RESOURCE_FOR_PARAM,
    RESOURCE_FOR_ROUTE,
    ROUTES,
    _id,
    _route_for,
    _url,
    sweep,
)

pytestmark = pytest.mark.asyncio

ROLE_MATRIX = Path(__file__).resolve().parents[3] / "docs" / "role-matrix.md"
CHECKED_ROLES = ("viewer", "member")
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Routes that change only the caller's own row, not the workspace's data. A
# viewer marking their own notification read is not a workspace write, and
# refusing it would leave them unable to clear their own bell. Listed by hand so
# a new route has to be thought about rather than inherit the exemption.
# Writes that change nothing in the workspace, only the caller's own session or
# their own unread markers. A viewer is allowed these by design: ending your own
# session is not an edit to the workspace, and a role that cannot log out is a
# role that cannot leave.
PERSONAL_WRITES = {
    ("POST", "/v1/api/notifications/{notification_id}/read"),
    ("POST", "/v1/api/notifications/read-all"),
    ("POST", "/v1/api/auth/logout"),
    # Ending a device you are signed in on is the same kind of act as logging
    # out: it changes nothing in the workspace, and a role that cannot end its
    # own sessions is a role that cannot leave a shared computer.
    ("DELETE", "/v1/api/auth/sessions/{session_id}"),
    ("POST", "/v1/api/auth/sessions/end-others"),
    # A second factor belongs to the person, not the workspace. A viewer who
    # cannot turn on their own authenticator is a viewer whose account is
    # weaker than the admin's for no reason.
    ("POST", "/v1/api/auth/mfa/enrol"),
    ("POST", "/v1/api/auth/mfa/confirm"),
    ("POST", "/v1/api/auth/mfa/disable"),
}

#: Routes where the RoleChecker is not the whole rule.
#
# A task belongs to the person who will do it, so a member who is not its owner
# is refused by the service rather than by the dependency. A 403 on these routes
# is the row rule doing its job; the over-permission check still applies to them,
# which is the direction that matters for a security test.
ROW_LEVEL_RULES = {
    ("PATCH", "/v1/api/tasks/{task_id}"),
    ("POST", "/v1/api/tasks/{task_id}/complete"),
    ("POST", "/v1/api/tasks/{task_id}/cancel"),
}


def _declared_roles(method: str, path: str):
    """The roles a route's own RoleChecker allows, or None for any role."""
    route = _route_for(method, path)
    stack = list(route.dependant.dependencies)
    while stack:
        dep = stack.pop()
        call = dep.call
        allowed = getattr(call, "allowed_roles", "missing")
        if allowed != "missing":
            return allowed
        stack.extend(getattr(dep, "dependencies", []) or [])
    raise AssertionError(f"{method} {path} declares no RoleChecker")


def _allows(declared, role: str) -> bool:
    if declared is None:
        return True
    return role.lower() in {name.lower() for name in declared}


def _request_for(method: str, path: str, params, body_fields, workspace):
    values = {
        name: workspace.value_for(name, method, path)
        for name in params
    }
    url = _url(path, values, QUERY_FOR.get((method, path)))
    body = BODY_FOR.get((method, path))
    return url, body


@pytest.fixture
def owner(sweep):
    """The workspace that owns the resources the sweep points at."""
    return sweep[0]


@pytest.fixture
def roles(owner, make_workspace_user, headers_for):
    """A viewer and a member inside the workspace that owns the resources."""
    return {
        role: headers_for(make_workspace_user(tenant_id=owner.tenant.id, role=role, name=f"A {role}"))
        for role in CHECKED_ROLES
    }


async def test_every_route_answers_only_the_roles_it_declares(client: AsyncClient, owner, roles):
    """
    One pass over the whole route table, one workspace, both roles.

    Parametrizing per route meant a fresh workspace per case and took longer
    than the rest of the suite; the offenders are named in the failure instead.
    """
    offenders = []
    for method, path, params, body_fields in ROUTES:
        declared = _declared_roles(method, path)
        url, body = _request_for(method, path, params, body_fields, owner)
        for role in CHECKED_ROLES:
            res = await client.request(method, url, json=body, headers=confirmed(roles[role]))
            allowed = _allows(declared, role)
            if res.status_code < 300 and not allowed:
                offenders.append(
                    f"{method} {path} answered {res.status_code} to a {role}, "
                    f"which its RoleChecker excludes ({declared})"
                )
            elif res.status_code == 403 and allowed and (method, path) not in ROW_LEVEL_RULES:
                offenders.append(
                    f"{method} {path} refused a {role} with 403 but allows it ({declared})"
                )
    assert offenders == [], "\n".join(offenders)


async def test_the_matrix_is_not_vacuous(client: AsyncClient, roles):
    """Both roles must reach something, or the sweep above proves nothing."""
    for role in CHECKED_ROLES:
        res = await client.get("/v1/api/contacts", headers=roles[role])
        assert res.status_code == 200, f"{role} cannot read contacts: {res.text}"


async def test_a_viewer_changes_nothing(client: AsyncClient, owner, roles):
    """
    The one rule the matrix exists for: a viewer reads and writes nothing.

    Read from the route table rather than a hand-written list, so a write route
    added tomorrow is covered without anyone remembering this file.
    """
    offenders = []
    for method, path, params, body_fields in ROUTES:
        if method not in WRITE_METHODS:
            continue
        if (method, path) in PERSONAL_WRITES:
            continue
        url, body = _request_for(method, path, params, body_fields, owner)
        res = await client.request(method, url, json=body, headers=confirmed(roles["viewer"]))
        if res.status_code < 300:
            offenders.append(f"{method} {path} -> {res.status_code}")
    assert offenders == [], "a viewer was allowed to write: " + ", ".join(offenders)


def test_the_written_matrix_matches_the_routes():
    """
    docs/role-matrix.md is generated from the route table.

    Regenerate with UPDATE_ROLE_MATRIX=1 pytest tests/integration/test_role_matrix.py.
    A new route that nobody wrote down fails here rather than in production.
    """
    generated = _render_matrix()
    if os.environ.get("UPDATE_ROLE_MATRIX") == "1":
        ROLE_MATRIX.write_text(generated)
        return
    assert ROLE_MATRIX.exists(), "docs/role-matrix.md is missing; regenerate it"
    assert ROLE_MATRIX.read_text() == generated, (
        "docs/role-matrix.md no longer matches the routes; regenerate it with "
        "UPDATE_ROLE_MATRIX=1"
    )


def _render_matrix() -> str:
    lines = [
        "# Role matrix",
        "",
        "Generated from the route table by tests/integration/test_role_matrix.py.",
        "Do not edit by hand: a new route makes this file stale and the test fails.",
        "",
        "| Method | Route | Declared roles |",
        "| --- | --- | --- |",
    ]
    for method, path, _params, _body in ROUTES:
        declared = _declared_roles(method, path)
        label = "any authenticated role" if declared is None else ", ".join(declared)
        lines.append(f"| {method} | `{path}` | {label} |")
    lines.append("")
    return "\n".join(lines)
