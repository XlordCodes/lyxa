# A campaign the queue never started must not look like it is about to send
#
# The class: **a state that says "in progress" written before the thing that makes
# it progress, with nothing to notice when that thing never happens.**
#
# A campaign is committed as "queued" and then published to the broker. A failed
# publish takes its rows back and returns the allowance - that path has a test. A
# process that dies between the two has no exception to catch: the campaign sits at
# "queued" for ever, the screen says it is about to send, and nothing in the
# codebase moves a row out of "queued" except a worker starting it.
#
# So a queued campaign says since when, and a reaper stops the ones that have waited
# longer than any queue this product runs. It says why on the campaign, returns the
# allowance nothing spent, and logs what it stopped. It leaves alone both halves of
# a live campaign: one queued a moment ago, and one a worker has already started.

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.core.config import settings
from app.models.bulk import BulkJob, BulkMessage
from app.services import bulk_service, send_quota

pytestmark = pytest.mark.asyncio


def _job(
    db_session,
    tenant_id,
    *,
    status="queued",
    queued_at=None,
    pending=3,
    channel="whatsapp",
    last_progress_at=None,
):
    job = BulkJob(
        tenant_id=tenant_id,
        template_name="promo",
        language_code="en_US",
        channel=channel,
        name="Stuck campaign",
        status=status,
        queued_at=queued_at,
        last_progress_at=last_progress_at,
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)
    for _ in range(pending):
        db_session.add(
            BulkMessage(
                job_id=job.id,
                tenant_id=tenant_id,
                to_number=f"+9199{uuid.uuid4().int % 10**8:08d}",
                status="pending",
            )
        )
    db_session.commit()
    return job


async def test_a_campaign_queued_long_ago_is_stopped_with_a_reason(
    db_session, test_user, monkeypatch
):
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 100)
    send_quota.reserve(test_user.tenant_id, 3)
    before = send_quota.used(test_user.tenant_id) or 0
    assert before >= 3, "the reservation did not take, so this test proves nothing"

    job = _job(
        db_session,
        test_user.tenant_id,
        queued_at=datetime.now(timezone.utc) - bulk_service.STUCK_AFTER - timedelta(minutes=5),
    )

    stopped = bulk_service.reap_stuck_campaigns(db_session)

    assert stopped == [job.id]
    db_session.refresh(job)
    assert job.status == "failed", "a campaign nothing started still looks like it will send"
    assert job.last_error and "nothing ever started it" in job.last_error
    assert job.completed_at is not None
    # The allowance a campaign never spent is not the workspace's to lose.
    assert send_quota.used(test_user.tenant_id) == before - 3


async def test_a_campaign_queued_a_moment_ago_is_left_alone(db_session, test_user):
    job = _job(
        db_session,
        test_user.tenant_id,
        queued_at=datetime.now(timezone.utc) - timedelta(minutes=2),
    )

    stopped = bulk_service.reap_stuck_campaigns(db_session)

    assert stopped == [], "the reaper stopped a campaign that was waiting its turn"
    db_session.refresh(job)
    assert job.status == "queued"
    assert job.last_error is None


async def test_a_campaign_a_worker_has_started_is_left_alone(db_session, test_user):
    """Running means somebody has it. A reaper that guesses about a live send turns
    one stuck row into a partial send, which is worse than the row it was chasing."""
    # A live send now says when it last moved, which is what tells it from one
    # whose worker died. Without the marker this row would be judged on its
    # queued_at, and a campaign that has been running for hours would be stopped
    # in the middle of a send - which is the mistake this test exists to prevent.
    job = _job(
        db_session,
        test_user.tenant_id,
        status="running",
        queued_at=datetime.now(timezone.utc) - bulk_service.STUCK_AFTER - timedelta(hours=1),
        last_progress_at=datetime.now(timezone.utc),
    )

    stopped = bulk_service.reap_stuck_campaigns(db_session)

    assert stopped == []
    db_session.refresh(job)
    assert job.status == "running"


async def test_a_campaign_that_was_never_dated_is_left_alone(db_session, test_user):
    """Rows queued before there was a queued_at cannot be judged: there is no honest
    way to date a queue entry that was never dated, and guessing at one would stop a
    campaign that may have just started."""
    job = _job(db_session, test_user.tenant_id, queued_at=None)

    stopped = bulk_service.reap_stuck_campaigns(db_session)

    assert stopped == []
    db_session.refresh(job)
    assert job.status == "queued"


async def test_the_scheduler_dates_a_campaign_when_it_queues_it(
    db_session, test_user, monkeypatch
):
    """
    The reaper can only judge a campaign it can date, and the scheduler is the door
    most campaigns come through. Without this, every reaped campaign would have a
    queued_at of None and the reaper would be blind - a guard that passes nothing.
    """
    from app.tasks import scheduler

    job = BulkJob(
        tenant_id=test_user.tenant_id,
        template_name="promo",
        language_code="en_US",
        channel="whatsapp",
        name="Scheduled campaign",
        status="scheduled",
        scheduled_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    # The scheduler takes a session and closes it, so hand it this one; closing a
    # SQLAlchemy session only gives the connection back, and the test re-reads the
    # row through the same object afterwards.
    monkeypatch.setattr(scheduler, "worker_session", lambda: db_session)
    monkeypatch.setattr(
        scheduler.process_bulk_whatsapp_job, "delay", lambda job_id: None, raising=False
    )

    result = scheduler.check_scheduled_jobs()

    assert result["dispatched"] == 1
    # The scheduler closes the session it was given, so read the row again.
    after = db_session.get(BulkJob, job.id)
    assert after.status == "queued"
    assert after.queued_at is not None, (
        "the campaign was queued with no date, so the reaper can never tell whether "
        "anything is ever going to start it"
    )
