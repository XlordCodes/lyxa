# A campaign whose worker died must not look like it is still sending
#
# The class: **a state that says "in progress" with nothing that records progress.**
#
# A campaign that is queued and never started has its own reaper, and that reaper
# says in words why it leaves "running" alone: a reaper that guesses about a live
# send turns one stuck campaign into a half-sent one. What it cannot see is the
# worker that died after the status moved. Nothing about a running campaign
# changes, so the row says in progress for ever and its allowance stays spent.
#
# The marker is the difference. The worker writes last_progress_at as it moves, and
# a running campaign whose marker is older than the floor is stopped - with only
# what never left returned to the day, because the messages already sent are sent.
#
# The half that matters most is the second test: a campaign touched a moment ago is
# left alone. A reaper that is wrong in that direction damages a real customer.

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.models.bulk import BulkJob, BulkMessage
from app.models.consent import ConsentEvent
from app.models.crm import Contact
from app.models.tenant import Tenant
from app.services import bulk_service, send_quota
from app.services.bulk_service import BulkService

pytestmark = pytest.mark.asyncio


def _running_job(db_session, tenant_id, *, last_progress_at, queued_at=None, pending=3, sent=2):
    job = BulkJob(
        tenant_id=tenant_id,
        template_name="promo",
        language_code="en_US",
        channel="whatsapp",
        name="A campaign with a dead worker",
        status="running",
        queued_at=queued_at or (datetime.now(timezone.utc) - timedelta(minutes=5)),
        last_progress_at=last_progress_at,
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)
    for status in ["pending"] * pending + ["sent"] * sent:
        db_session.add(
            BulkMessage(
                job_id=job.id,
                tenant_id=tenant_id,
                to_number=f"+9198{uuid.uuid4().int % 10**8:08d}",
                status=status,
            )
        )
    db_session.commit()
    return job


async def test_a_campaign_touched_moments_ago_is_left_alone(db_session, test_user):
    """
    The half that damages a customer if it is wrong: a slow send is not a dead one.
    """
    job = _running_job(
        db_session,
        test_user.tenant_id,
        last_progress_at=datetime.now(timezone.utc) - timedelta(minutes=5),
    )

    stopped = bulk_service.reap_stuck_campaigns(db_session)

    assert stopped == [], "a campaign that moved five minutes ago was stopped"
    db_session.refresh(job)
    assert job.status == "running"


async def test_a_campaign_that_stopped_moving_is_stopped_and_says_so(db_session, test_user, monkeypatch):
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 100)
    # The campaign reserved its whole list when it was created.
    send_quota.reserve(test_user.tenant_id, 5)
    before = send_quota.used(test_user.tenant_id) or 0
    assert before >= 5, "the reservation did not take, so this test proves nothing"

    job = _running_job(
        db_session,
        test_user.tenant_id,
        last_progress_at=datetime.now(timezone.utc) - bulk_service.RUNNING_FLOOR - timedelta(minutes=5),
        pending=3,
        sent=2,
    )

    stopped = bulk_service.reap_stuck_campaigns(db_session)

    assert stopped == [job.id]
    db_session.refresh(job)
    assert job.status == "failed", "a campaign whose worker died still looks like it is sending"
    assert job.last_error and "stopped moving" in job.last_error
    # Only what never left comes back: three pending, not the two already sent.
    after = send_quota.used(test_user.tenant_id) or 0
    assert after == before - 3, f"the day gave back {before - after}, not the three that never left"


async def test_a_running_row_from_before_the_marker_is_judged_on_when_it_was_queued(
    db_session, test_user
):
    """
    Rows written before this column existed have no marker to read.

    Reading them as "never moved" would stop live sends on the first sweep after
    the deploy; reading them as "just moved" would leave them live for ever. The
    fallback is queued_at, which is when anything last certainly happened.
    """
    job = _running_job(
        db_session,
        test_user.tenant_id,
        last_progress_at=None,
        queued_at=datetime.now(timezone.utc) - bulk_service.RUNNING_FLOOR - timedelta(hours=1),
    )

    stopped = bulk_service.reap_stuck_campaigns(db_session)

    assert stopped == [job.id]
    db_session.refresh(job)
    assert job.status == "failed"


async def test_a_run_that_works_writes_the_marker_it_is_judged_on(db_session, test_user, monkeypatch):
    """
    The reaper is only as honest as the marker it reads.

    A worker that never wrote one would leave every real campaign looking dead
    two hours after it started, so this runs a campaign to the end and checks the
    marker is there. The send itself is patched: nothing here goes near a real
    number.
    """
    tenant = db_session.query(Tenant).filter(Tenant.id == test_user.tenant_id).one()
    tenant.wa_access_token = "test-token"
    tenant.wa_phone_number_id = "123456789"
    contact = Contact(
        tenant_id=test_user.tenant_id,
        name="Marker Check",
        phone="+919400099001",
        owner_id=test_user.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    db_session.add(
        ConsentEvent(
            tenant_id=test_user.tenant_id,
            contact_id=contact.id,
            channel="whatsapp",
            purpose="marketing",
            action="granted",
            basis="explicit",
            source="in_person",
            wording="Send me the offers.",
        )
    )
    job = BulkJob(
        tenant_id=test_user.tenant_id,
        template_name="promo",
        language_code="en_US",
        channel="whatsapp",
        status="queued",
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)
    db_session.add(
        BulkMessage(
            job_id=job.id,
            tenant_id=test_user.tenant_id,
            to_number=contact.phone,
            status="pending",
        )
    )
    db_session.commit()

    monkeypatch.setattr(
        bulk_service.whatsapp_client,
        "send_template_sync",
        lambda **kwargs: {"messages": [{"id": "wamid"}]},
    )
    BulkService(db_session).run_job(job.id)

    db_session.refresh(job)
    assert job.last_progress_at is not None, (
        "a campaign ran and left no marker, so the reaper would stop the next real one"
    )
