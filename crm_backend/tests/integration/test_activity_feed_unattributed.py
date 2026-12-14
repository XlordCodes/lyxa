# tests/integration/test_activity_feed_unattributed.py
"""
The activity rows that have no user, and the one thing that makes deleting them
acceptable.

Migration 0036 gives activity_feed a tenant_id, backfills it from the user's
workspace, and then deletes every row it could not attribute - which in practice
is every row recorded with no user at all. That delete is only harmless if
nothing ever shows those rows to anyone, so that is what this file pins down:
both read paths and the API that fronts one of them, each asked for a row it
must not return.

If somebody later adds a workspace-wide feed that reads activity_feed by tenant
alone, this test fails, which is the point. The migration would then be deleting
data a customer can see, and it would need to keep the rows instead.
"""

import uuid

import pytest

from app.models.audit import ActivityFeed
from app.repos.audit_repo import ActivityRepo

pytestmark = pytest.mark.asyncio


def _feed(db, tenant_id, user_id, message, category="general"):
    row = ActivityFeed(
        tenant_id=tenant_id,
        user_id=user_id,
        message=message,
        category=category,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


async def test_a_row_with_no_user_is_not_returned_by_either_read_path(
    db_session, make_workspace_user, client, headers_for
):
    me = make_workspace_user()
    tag = uuid.uuid4().hex[:6]

    attributed = _feed(db_session, me.tenant_id, me.id, f"attributed {tag}")
    _feed(db_session, me.tenant_id, None, f"no user {tag}", category="create")

    repo = ActivityRepo(db_session)
    mine = repo.recent_for_user(me.id)
    tenant_feed = repo.get_smart_tenant_feed(me.tenant_id, me.id)

    assert attributed in mine, "a row with a user must still be shown to that user"
    assert all(row.user_id is not None for row in mine), [r.message for r in mine]
    assert all(row.user_id is not None for row in tenant_feed), [r.message for r in tenant_feed]

    # And through the API the dashboard actually calls.
    # As the user who owns the attributed row, in their own workspace: the
    # point is what that workspace's feed returns, not what a stranger sees.
    response = await client.get(
        "/v1/api/audit/activity?limit=100", headers=headers_for(me)
    )
    assert response.status_code == 200, response.text
    messages = [item["message"] for item in response.json()]
    assert f"attributed {tag}" in messages
    assert f"no user {tag}" not in messages
