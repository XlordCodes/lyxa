# tests/integration/test_saved_replies.py
"""
Canned answers: the workspace writes them, a member inserts and edits them, and
nothing sends on its own.
"""
import pytest

from app.core.roles import ROLE_MEMBER, ROLE_VIEWER

pytestmark = pytest.mark.asyncio


@pytest.fixture
def workspace(test_workspace):
    tenant, _roles = test_workspace
    return tenant


async def test_a_member_saves_an_answer_and_everyone_can_read_it(
    client, headers_for, make_workspace_user, workspace
):
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")

    created = await client.post(
        "/v1/api/saved-replies",
        json={"title": "Delivery time", "body": "Your order reaches you in 4 to 6 working days."},
        headers=headers_for(member),
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["title"] == "Delivery time"

    listed = await client.get("/v1/api/saved-replies", headers=headers_for(viewer))
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()] == [body["id"]]


async def test_a_viewer_cannot_write_one(client, headers_for, make_workspace_user, workspace):
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=workspace.id, name="Viewer")

    refused = await client.post(
        "/v1/api/saved-replies",
        json={"title": "Payment terms", "body": "Payment is due in 15 days."},
        headers=headers_for(viewer),
    )
    assert refused.status_code == 403, refused.text


async def test_a_saved_answer_can_be_edited_and_removed(
    client, headers_for, make_workspace_user, workspace
):
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")
    created = await client.post(
        "/v1/api/saved-replies",
        json={"title": "Payment terms", "body": "Payment is due in 15 days."},
        headers=headers_for(member),
    )
    reply_id = created.json()["id"]

    edited = await client.patch(
        f"/v1/api/saved-replies/{reply_id}",
        json={"title": "Payment terms", "body": "Payment is due in 30 days."},
        headers=headers_for(member),
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["body"] == "Payment is due in 30 days."

    removed = await client.delete(
        f"/v1/api/saved-replies/{reply_id}", headers=headers_for(member)
    )
    assert removed.status_code == 200, removed.text

    after = await client.get("/v1/api/saved-replies", headers=headers_for(member))
    assert after.json() == []


async def test_another_workspaces_answer_is_not_there(
    client, headers_for, make_workspace_user, workspace
):
    """A saved answer from another workspace answers 404, like one that is gone."""
    from app.models.saved_reply import SavedReply

    mine = make_workspace_user(role=ROLE_MEMBER, tenant_id=workspace.id, name="Member")
    created = await client.post(
        "/v1/api/saved-replies",
        json={"title": "Delivery time", "body": "Four to six working days."},
        headers=headers_for(mine),
    )
    reply_id = created.json()["id"]

    other = make_workspace_user(role=ROLE_MEMBER, name="Other workspace member")
    assert other.tenant_id != workspace.id

    listed = await client.get("/v1/api/saved-replies", headers=headers_for(other))
    assert listed.status_code == 200
    assert listed.json() == []

    refused = await client.patch(
        f"/v1/api/saved-replies/{reply_id}",
        json={"title": "Mine now", "body": "Changed."},
        headers=headers_for(other),
    )
    assert refused.status_code == 404, refused.text
