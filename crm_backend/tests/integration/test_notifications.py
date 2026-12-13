# tests/integration/test_notifications.py
"""
The bell: what happened, for the person it happened to.

Two boundaries are the point of this file. A notification is tenant-scoped like
every other row, and it is also addressed to one person: a colleague in the same
workspace must not be able to read it, and another workspace must not see it at
all. Someone else's id is not found rather than forbidden, because a 403 would
confirm the row exists.

The last two tests are the promise that a notification can never take work down
with it: the insert failing must not fail the campaign it describes, and a
repeated event must write one row rather than raising.
"""

import pytest
from httpx import AsyncClient

from app.models.bulk import BulkJob
from app.models.notification import Notification
from app.services import notifications

def _job(db, tenant_id: int, created_by: int | None = None, status: str = "completed") -> BulkJob:
    job = BulkJob(
        tenant_id=tenant_id,
        channel="whatsapp",
        name="Diwali offer",
        template_name="offer",
        status=status,
        created_by=created_by,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


@pytest.mark.asyncio
async def test_a_notification_is_only_for_the_person_it_was_addressed_to(
    client: AsyncClient, db_session, make_workspace_user
):
    """Two people, one workspace: the second one sees nothing."""
    alice = make_workspace_user(name="Alice")
    bob = make_workspace_user(name="Bob", tenant_id=alice.tenant_id)

    assert notifications.notify(
        session=db_session,
        tenant_id=alice.tenant_id,
        user_ids=[alice.id],
        kind="campaign_finished",
        title="Diwali offer finished",
        body="Every message was sent.",
        link="/campaigns",
    )

    alice_headers = {"Authorization": f"Bearer {_token(alice)}"}
    bob_headers = {"Authorization": f"Bearer {_token(bob)}"}

    alice_list = await client.get("/v1/api/notifications", headers=alice_headers)
    bob_list = await client.get("/v1/api/notifications", headers=bob_headers)

    assert alice_list.status_code == 200, alice_list.text
    assert len(alice_list.json()["items"]) == 1
    assert alice_list.json()["unread_count"] == 1
    assert bob_list.json()["items"] == []
    assert bob_list.json()["unread_count"] == 0

    # Bob naming Alice's notification is a 404, not a 403 that confirms it.
    stolen = await client.post(
        f"/v1/api/notifications/{alice_list.json()['items'][0]['id']}/read",
        headers=bob_headers,
    )
    assert stolen.status_code == 404

    still_unread = await client.get("/v1/api/notifications", headers=alice_headers)
    assert still_unread.json()["unread_count"] == 1


@pytest.mark.asyncio
async def test_another_workspace_cannot_see_or_touch_it(
    client: AsyncClient, db_session, make_workspace_user
):
    """A notification belongs to one workspace as well as one person."""
    ours = make_workspace_user(name="Ours")
    theirs = make_workspace_user(name="Theirs")

    notifications.notify(
        session=db_session,
        tenant_id=ours.tenant_id,
        user_ids=[ours.id],
        kind="import_failed",
        title="The lead import failed",
    )

    rows = (
        client.get("/v1/api/notifications", headers={"Authorization": f"Bearer {_token(theirs)}"})
    )
    answer = await rows
    assert answer.status_code == 200
    assert answer.json()["items"] == []


@pytest.mark.asyncio
async def test_the_unread_count_follows_what_was_read(
    client: AsyncClient, db_session, make_workspace_user
):
    user = make_workspace_user(name="Owner")
    headers = {"Authorization": f"Bearer {_token(user)}"}

    for index in range(3):
        notifications.notify(
            session=db_session,
            tenant_id=user.tenant_id,
            user_ids=[user.id],
            kind="campaign_finished",
            title=f"Campaign {index} finished",
        )

    listed = (await client.get("/v1/api/notifications", headers=headers)).json()
    assert listed["unread_count"] == 3
    # Newest first.
    assert [item["title"] for item in listed["items"]] == [
        "Campaign 2 finished",
        "Campaign 1 finished",
        "Campaign 0 finished",
    ]

    first = listed["items"][0]["id"]
    marked = await client.post(f"/v1/api/notifications/{first}/read", headers=headers)
    assert marked.status_code == 204

    after_one = (await client.get("/v1/api/notifications", headers=headers)).json()
    assert after_one["unread_count"] == 2

    everything = await client.post("/v1/api/notifications/read-all", headers=headers)
    assert everything.status_code == 200
    assert everything.json()["marked_read"] == 2

    final = (await client.get("/v1/api/notifications", headers=headers)).json()
    assert final["unread_count"] == 0


@pytest.mark.asyncio
async def test_the_list_pages_backwards_without_repeating(
    client: AsyncClient, db_session, make_workspace_user
):
    """A cursor of the last id seen, so a new notification cannot shift a page."""
    user = make_workspace_user(name="Owner")
    headers = {"Authorization": f"Bearer {_token(user)}"}

    for index in range(3):
        notifications.notify(
            session=db_session,
            tenant_id=user.tenant_id,
            user_ids=[user.id],
            kind="campaign_finished",
            title=f"Campaign {index} finished",
        )

    page = (await client.get("/v1/api/notifications?limit=2", headers=headers)).json()
    assert len(page["items"]) == 2

    older = (
        await client.get(
            f"/v1/api/notifications?limit=2&before={page['items'][-1]['id']}",
            headers=headers,
        )
    ).json()
    assert [item["title"] for item in older["items"]] == ["Campaign 0 finished"]


def test_a_failed_notification_write_does_not_fail_the_campaign(
    db_session, make_workspace_user, monkeypatch
):
    """
    The campaign has already sent. A bell that cannot be written loses a row,
    never a campaign.
    """
    user = make_workspace_user(name="Owner")
    job = _job(db_session, user.tenant_id, created_by=user.id, status="completed")

    class _Unwritable:
        """A notification row that cannot be constructed at all."""

        def __init__(self, *args, **kwargs):
            raise RuntimeError("notification database is unreachable")

    monkeypatch.setattr(notifications, "Notification", _Unwritable)

    # It returns False rather than raising, so the caller's work carries on.
    assert notifications.campaign_finished(db_session, job) is False

    db_session.refresh(job)
    assert job.status == "completed"
    assert (
        db_session.query(Notification).filter(Notification.tenant_id == job.tenant_id).count()
        == 0
    )


def test_the_same_event_twice_is_one_row(db_session, make_workspace_user):
    """One rejected credential is one notification, not one per failed message."""
    user = make_workspace_user(name="Owner")

    for _ in range(3):
        notifications.whatsapp_credentials_rejected(
            db_session,
            tenant_id=user.tenant_id,
            number="+919444285541",
            provider_code="131031",
        )

    rows = (
        db_session.query(Notification)
        .filter(
            Notification.tenant_id == user.tenant_id,
            Notification.kind == "whatsapp_credentials_rejected",
        )
        .all()
    )
    assert len(rows) == 1
    # It says what was observed, and whose number it was.
    assert "rejected the credentials" in rows[0].title
    assert "131031" in rows[0].body
    assert "+919444285541" in rows[0].body
    assert rows[0].link == "/settings"


def test_a_campaign_that_stopped_tells_the_person_who_launched_it(
    db_session, make_workspace_user
):
    user = make_workspace_user(name="Owner")
    job = _job(db_session, user.tenant_id, created_by=user.id, status="completed")

    assert notifications.campaign_finished(db_session, job) is True

    row = (
        db_session.query(Notification)
        .filter(
            Notification.tenant_id == user.tenant_id,
            Notification.user_id == user.id,
            Notification.kind == "campaign_finished",
        )
        .one()
    )
    assert "Diwali offer" in row.title
    assert row.link == "/campaigns"


def _token(user) -> str:
    """A token for this user, minted the way the login route mints one."""
    from app.authentication.router import create_access_token

    return create_access_token(
        data={
            "sub": user.email,
            "id": user.id,
            "tenant_id": user.tenant_id,
            "tv": user.token_version or 0,
        }
    )
