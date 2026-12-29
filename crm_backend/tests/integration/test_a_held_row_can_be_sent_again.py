# tests/integration/test_a_held_row_can_be_sent_again.py
"""
A message the per-minute limit stopped could only be sent by rebuilding the campaign.

That is the wrong answer twice over: the campaign report keeps saying "too many at
once" for a row that would go out fine a minute later, and the only way to send it
is to build the campaign again - which sends it to everybody else a second time.

So the rows go back in the queue on the campaign they belong to. What this file
pins is what a second press must not do:

- **It does not send a skipped row.** Skipped is "no marketing consent" or a
  personalisation with a hole in it. A second press is not consent.
- **It does not take the day for granted.** The stopped messages were given back
  to the day when the campaign finished, so they are reserved again before a row
  moves, and a day with no room refuses with the sentence every other door uses.
- **It does not leave a row queued with nothing to run it.** A broker that will
  not take the job puts every row back where it was, with the reason it carried.
"""

import uuid

import pytest
import redis as redis_lib
from httpx import AsyncClient
from unittest.mock import MagicMock

from app.core.cache import redis_kwargs
from app.core.config import settings
from app.models.bulk import BulkJob, BulkMessage
from app.services import send_quota

pytestmark = pytest.mark.asyncio

HOLD_REASON = "This number had already had its ten this minute."
SKIP_REASON = "no marketing consent for this customer"


@pytest.fixture
def workspace(test_workspace, db_session):
    tenant, _roles = test_workspace
    tenant.wa_phone_number_id = "109900000000001"
    tenant.wa_access_token = "EAAG_test"
    tenant.wa_business_account_id = "109900000000002"
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


@pytest.fixture
def day(monkeypatch, workspace):
    """
    A day with room in it, counted from zero for this workspace.

    The counter lives in Redis and outlives a rolled-back test, and a tenant id
    repeats across tests in one gate slice, so the key is cleared rather than
    inherited.
    """
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 100)
    redis_lib.Redis(**redis_kwargs(), decode_responses=True).delete(
        send_quota.quota_key(workspace.id)
    )
    return workspace


def _campaign(
    db_session,
    tenant_id: int,
    *,
    status: str = "held",
    held: int = 3,
    sent: int = 1,
    skipped: int = 1,
    failed: int = 0,
) -> BulkJob:
    """A campaign with one row in each state a finished send leaves behind."""
    job = BulkJob(
        tenant_id=tenant_id,
        channel="whatsapp",
        name="March offer",
        template_name="order_ready",
        language_code="en_US",
        status=status,
    )
    db_session.add(job)
    db_session.flush()

    rows = []
    for i in range(held):
        rows.append(
            BulkMessage(
                job_id=job.id,
                tenant_id=tenant_id,
                to_number=f"+9190000100{i:02d}",
                status="held",
                last_error=HOLD_REASON,
            )
        )
    for i in range(sent):
        rows.append(
            BulkMessage(
                job_id=job.id,
                tenant_id=tenant_id,
                to_number=f"+9190000200{i:02d}",
                status="sent",
            )
        )
    for i in range(skipped):
        rows.append(
            BulkMessage(
                job_id=job.id,
                tenant_id=tenant_id,
                to_number=f"+9190000300{i:02d}",
                status="skipped",
                last_error=SKIP_REASON,
            )
        )
    for i in range(failed):
        rows.append(
            BulkMessage(
                job_id=job.id,
                tenant_id=tenant_id,
                to_number=f"+9190000400{i:02d}",
                status="failed",
                last_error="The provider rejected this message.",
            )
        )
    db_session.add_all(rows)
    db_session.commit()
    db_session.refresh(job)
    return job


def _rows(db_session, job_id: int):
    db_session.expire_all()
    return db_session.query(BulkMessage).filter(BulkMessage.job_id == job_id).all()


def _by_status(db_session, job_id: int):
    rows = _rows(db_session, job_id)
    out = {}
    for row in rows:
        out.setdefault(row.status, []).append(row)
    return out


async def test_a_stopped_message_goes_back_in_the_queue(
    client: AsyncClient, auth_headers, db_session, day, monkeypatch
):
    """Three held rows, one call, and the campaign is queued with them in it."""
    queued = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", queued)
    job = _campaign(db_session, day.id, held=3, sent=1, skipped=1)

    res = await client.post(f"/v1/api/campaigns/{job.id}/resend-held", headers=auth_headers)

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["requeued"] == 3
    assert body["campaign"]["status"] == "queued"
    assert body["campaign"]["counts"]["pending"] == 3
    assert body["campaign"]["counts"].get("held") is None
    queued.assert_called_once_with(job.id)

    pending = [row for row in _rows(db_session, job.id) if row.status == "pending"]
    assert len(pending) == 3
    assert all(row.last_error is None for row in pending), (
        "a queued row still carries the refusal it was held with"
    )
    assert send_quota.used(day.id) == 3, "the second attempt was not reserved against the day"


async def test_a_second_attempt_leaves_a_skipped_message_alone(
    client: AsyncClient, auth_headers, db_session, day, monkeypatch
):
    """
    The one that matters: a row that was skipped for consent is not re-sent.

    Skipping is the product's promise to a person who said no. A button that puts
    every row with a reason back in the queue would break that promise on the
    first press of a second attempt.
    """
    queued = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", queued)
    job = _campaign(db_session, day.id, held=2, sent=1, skipped=2, failed=1)

    res = await client.post(f"/v1/api/campaigns/{job.id}/resend-held", headers=auth_headers)

    assert res.status_code == 200, res.text
    assert res.json()["requeued"] == 2

    by_status = {}
    for row in _rows(db_session, job.id):
        by_status.setdefault(row.status, []).append(row)
    assert len(by_status["skipped"]) == 2, "a skipped row was queued again"
    assert all(row.last_error == SKIP_REASON for row in by_status["skipped"])
    assert len(by_status["failed"]) == 1, "a failed row was queued again"
    assert len(by_status["sent"]) == 1
    assert send_quota.used(day.id) == 2, "the day was charged for rows that were not queued"


async def test_a_campaign_that_is_still_sending_is_left_alone(
    client: AsyncClient, auth_headers, db_session, day, monkeypatch
):
    """A worker has this campaign. Putting rows back would hand it work mid-run."""
    queued = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", queued)
    job = _campaign(db_session, day.id, status="running", held=2)

    res = await client.post(f"/v1/api/campaigns/{job.id}/resend-held", headers=auth_headers)

    assert res.status_code == 409, res.text
    assert "still sending" in res.json()["detail"]
    by_status = _by_status(db_session, job.id)
    assert len(by_status.get("held", [])) == 2, "a running campaign's held rows moved"
    assert not by_status.get("pending"), "a running campaign was handed rows to send"
    queued.assert_not_called()
    assert send_quota.used(day.id) == 0


async def test_a_day_with_no_room_refuses_and_every_row_stays_where_it_was(
    client: AsyncClient, auth_headers, db_session, day, monkeypatch
):
    """The allowance is taken before a row moves, so a refusal costs nothing."""
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 1)
    queued = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", queued)
    job = _campaign(db_session, day.id, held=2)

    res = await client.post(f"/v1/api/campaigns/{job.id}/resend-held", headers=auth_headers)

    assert res.status_code == 429, res.text
    detail = res.json()["detail"]
    assert "can send 1 messages a day" in detail, detail
    assert "1 left today" in detail, detail
    assert "would send 2" in detail, detail

    by_status = _by_status(db_session, job.id)
    assert len(by_status.get("held", [])) == 2, "a refused attempt left rows queued"
    assert not by_status.get("pending")
    assert all(row.last_error == HOLD_REASON for row in by_status["held"])
    queued.assert_not_called()
    assert send_quota.used(day.id) == 0, "a refused attempt kept part of the day"


async def test_a_queue_that_cannot_be_reached_puts_every_row_back(
    client: AsyncClient, auth_headers, db_session, day, monkeypatch
):
    """A row queued with nothing to run it is a message nobody will ever send."""

    def down(_job_id):
        raise RuntimeError("broker refused the publish")

    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", down)
    job = _campaign(db_session, day.id, held=2)

    res = await client.post(f"/v1/api/campaigns/{job.id}/resend-held", headers=auth_headers)

    assert res.status_code == 503, res.text
    assert "nothing was sent again" in res.json()["detail"]

    by_status = _by_status(db_session, job.id)
    assert len(by_status.get("held", [])) == 2, "rows stayed queued after a failed publish"
    assert not by_status.get("pending"), "rows stayed queued after a failed publish"
    assert all(row.last_error == HOLD_REASON for row in by_status["held"]), (
        "the reason each row was held with was lost when the publish failed"
    )
    after = db_session.get(BulkJob, job.id)
    assert after.status == "held"
    assert after.queued_at is None, "a campaign that was never queued says when it was queued"
    assert send_quota.used(day.id) == 0, "the allowance stayed spent on a send that never queued"


async def test_a_campaign_with_nothing_stopped_says_so(
    client: AsyncClient, auth_headers, db_session, day
):
    """No held rows is not an error to hide: the person is told there is nothing to do."""
    job = _campaign(db_session, day.id, held=0, sent=2, skipped=1)

    res = await client.post(f"/v1/api/campaigns/{job.id}/resend-held", headers=auth_headers)

    assert res.status_code == 400, res.text
    assert "nothing to send again" in res.json()["detail"]
    assert send_quota.used(day.id) == 0


async def test_another_workspaces_campaign_is_not_found(
    client: AsyncClient, auth_headers, db_session, day, other_workspace_campaign
):
    """The sweep runs this too; here it is with a campaign that really exists."""
    res = await client.post(
        f"/v1/api/campaigns/{other_workspace_campaign}/resend-held", headers=auth_headers
    )

    assert res.status_code == 404, res.text


@pytest.fixture
def other_workspace_campaign(db_session):
    """A campaign in a workspace that is not this request's."""
    from app.models.tenant import Tenant

    other = Tenant(name=f"Other {uuid.uuid4().hex[:8]}")
    db_session.add(other)
    db_session.commit()
    db_session.refresh(other)
    job = BulkJob(
        tenant_id=other.id,
        channel="whatsapp",
        name="Someone else's offer",
        template_name="order_ready",
        language_code="en_US",
        status="held",
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)
    db_session.add(
        BulkMessage(
            job_id=job.id,
            tenant_id=other.id,
            to_number="+919000050001",
            status="held",
            last_error=HOLD_REASON,
        )
    )
    db_session.commit()
    return job.id
