# tests/integration/test_audit_log_view.py
"""
The workspace owner can read their own trail, and it records the change that
matters most.

The checklist asks one question of this: as an owner, find yesterday's
permission change without asking anybody. That only works if two things hold -
the permission change is written to the trail at all, and the trail answers the
owner rather than a developer reading a log file.

So these tests drive the real route that hands out a role and then read the
trail back through the API, as the owner would.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.models.audit import AuditLog
from app.models.auth import User

pytestmark = pytest.mark.asyncio


def _row(db, tenant_id: int, actor_id: int | None, entity: str, action: str, **extra) -> AuditLog:
    row = AuditLog(
        tenant_id=tenant_id,
        actor_id=actor_id,
        entity=entity,
        entity_id=extra.get("entity_id"),
        action=action,
        changes=extra.get("changes") or {},
        meta={},
    )
    db.add(row)
    db.commit()
    return row


@pytest.fixture
def workspace(db_session, make_workspace_user):
    owner = make_workspace_user(role="admin", name="Owner")
    colleague = make_workspace_user(
        role="member", tenant_id=owner.tenant_id, name="Colleague"
    )
    return owner, colleague


async def test_an_owner_can_find_yesterdays_permission_change(
    client: AsyncClient, db_session, workspace, headers_for, confirm_for
):
    """
    Hand a colleague a new role, then find that change in the workspace's trail.

    The trail is read through the API with the owner's own token, which is the
    only thing that makes it their evidence rather than a server log.
    """
    owner, colleague = workspace

    res = await client.post(
        f"/v1/api/roles/users/{colleague.id}/assign",
        json={"role_name": "viewer"},
        headers=confirm_for(headers_for(owner)),
    )
    assert res.status_code == 200, res.text

    trail = await client.get("/v1/api/audit/logs", headers=headers_for(owner))
    assert trail.status_code == 200, trail.text
    rows = trail.json()

    changes = [r for r in rows if r["entity"] == "User" and r["entity_id"] == colleague.id]
    assert len(changes) == 1, f"the permission change is not in the trail: {rows}"
    row = changes[0]
    assert row["action"] == "update"
    assert row["actor_id"] == owner.id, "the trail must say who handed the role out"
    assert row["changes"]["role"]["new"] == "viewer"
    assert row["changes"]["role"]["old"] == "member", (
        "the trail must say what the role was, or the reader cannot tell what changed"
    )


async def test_the_trail_is_readable_months_later_and_in_order(
    client: AsyncClient, db_session, workspace, headers_for
):
    """
    Old rows stay readable, newest first, and a timestamp says which day it was.

    The row is written with an explicit UTC time in the past, the way a change
    made yesterday would be, rather than relying on the clock during the test.
    """
    owner, colleague = workspace
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    old = _row(db_session, owner.tenant_id, colleague.id, "Lead", "create", entity_id=7)
    old.created_at = yesterday
    db_session.commit()

    res = await client.get("/v1/api/audit/logs", headers=headers_for(owner))
    assert res.status_code == 200, res.text
    rows = res.json()

    assert rows[0]["id"] == old.id, "the newest change has to come first"
    stamped = rows[0]["created_at"]

    # An instant without an offset is read as local time by every browser, which
    # moves a change by hours for anyone not on the server's clock. With one, the
    # reader's own browser can put it on the right day.
    parsed = datetime.fromisoformat(stamped)
    assert parsed.tzinfo is not None, f"the time must carry its offset, got {stamped!r}"
    assert abs((parsed - yesterday).total_seconds()) < 2, (
        f"the time must be the instant the change happened, got {stamped!r} for {yesterday!r}"
    )


async def test_asking_for_one_persons_changes_answers_with_only_theirs(
    client: AsyncClient, db_session, workspace, headers_for
):
    """
    The actor filter has to filter. It used to be accepted and dropped, so the
    answer to "what did this person change" was everybody's changes.
    """
    owner, colleague = workspace
    _row(db_session, owner.tenant_id, owner.id, "Contact", "create", entity_id=1)
    _row(db_session, owner.tenant_id, colleague.id, "Deal", "update", entity_id=2)

    res = await client.get(
        f"/v1/api/audit/logs?user_id={colleague.id}", headers=headers_for(owner)
    )
    assert res.status_code == 200, res.text
    rows = res.json()

    assert rows, "the colleague made a change and it must come back"
    assert {r["actor_id"] for r in rows} == {colleague.id}, (
        f"the filter returned other people's rows: {rows}"
    )
    assert {r["entity"] for r in rows} == {"Deal"}


async def test_a_system_change_with_no_actor_is_still_the_workspaces_own(
    client: AsyncClient, db_session, workspace, headers_for
):
    """
    An automated row has no actor, and it belongs to the workspace all the same.

    Reading the trail through the actor's user would hide every one of these,
    which is why the tenant is read from the row.
    """
    owner, _colleague = workspace
    _row(db_session, owner.tenant_id, None, "Invoice", "update", entity_id=3)

    res = await client.get("/v1/api/audit/logs", headers=headers_for(owner))
    assert res.status_code == 200, res.text
    rows = res.json()

    system_rows = [r for r in rows if r["actor_id"] is None]
    assert len(system_rows) == 1, f"the automated change is missing: {rows}"
    assert system_rows[0]["entity"] == "Invoice"


async def test_another_workspaces_trail_is_not_readable(
    client: AsyncClient, db_session, workspace, make_workspace_user, headers_for
):
    owner, _colleague = workspace
    stranger = make_workspace_user(role="admin", name="Stranger")
    _row(db_session, stranger.tenant_id, stranger.id, "Contact", "delete", entity_id=99)

    res = await client.get("/v1/api/audit/logs", headers=headers_for(owner))
    assert res.status_code == 200, res.text
    rows = res.json()

    assert all(r["entity_id"] != 99 for r in rows), (
        "another workspace's change appeared in this one's trail"
    )


async def test_a_viewer_is_refused_the_trail_at_the_route(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The screen hides the trail from a viewer; the route has to refuse one.

    A hidden control is not a permission. If the endpoint answered a viewer, the
    screen would be the only thing keeping them out, and the screen is not the
    thing an attacker talks to.
    """
    admin = make_workspace_user(role="admin", name="Owner")
    viewer = make_workspace_user(role="viewer", tenant_id=admin.tenant_id, name="Reader")
    _row(db_session, admin.tenant_id, admin.id, "User", "update", entity_id=5)

    refused = await client.get("/v1/api/audit/logs", headers=headers_for(viewer))
    assert refused.status_code == 403, refused.text

    allowed = await client.get("/v1/api/audit/logs", headers=headers_for(admin))
    assert allowed.status_code == 200, allowed.text
    assert allowed.json(), "the admin still reads the same trail"


async def test_a_member_is_refused_the_trail_at_the_route(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """The same for a member: operational access is not security history."""
    admin = make_workspace_user(role="admin", name="Owner")
    member = make_workspace_user(role="member", tenant_id=admin.tenant_id, name="Ops")

    refused = await client.get("/v1/api/audit/logs", headers=headers_for(member))
    assert refused.status_code == 403, refused.text
