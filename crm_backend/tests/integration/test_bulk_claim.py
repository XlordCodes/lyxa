# tests/integration/test_bulk_claim.py
"""
Two workers, one job, every message sent once.

A campaign that is retried, or picked up by a second worker while the first is
still running, must not send a message twice. The claim is what makes that true:
one conditional UPDATE that returns the rows it changed.
"""

import pytest

from app.models.bulk import BulkJob, BulkMessage
from app.services.bulk_service import _claim, _release

def _job(db, tenant_id: int, count: int) -> BulkJob:
    job = BulkJob(
        tenant_id=tenant_id,
        name="March offer",
        template_name="order_ready",
        status="queued",
        components=[],
    )
    db.add(job)
    db.flush()
    for index in range(count):
        db.add(
            BulkMessage(
                job_id=job.id,
                to_number=f"+9190000{index:05d}",
                status="pending",
            )
        )
    db.commit()
    return job


def test_a_second_worker_gets_nothing_the_first_one_claimed(db_session, test_user):
    job = _job(db_session, test_user.tenant_id, 3)

    first = _claim(db_session, job.id)
    assert len(first) == 3
    assert all(message.status == "sending" for message in first)

    second = _claim(db_session, job.id)
    assert second == []


def test_two_claims_never_share_a_message(db_session, test_user):
    job = _job(db_session, test_user.tenant_id, 120)

    first = {message.id for message in _claim(db_session, job.id)}
    second = {message.id for message in _claim(db_session, job.id)}

    assert len(first) == 50
    assert len(second) == 50
    assert first.isdisjoint(second)


def test_released_messages_come_back_to_the_queue(db_session, test_user):
    job = _job(db_session, test_user.tenant_id, 2)

    _claim(db_session, job.id)
    assert _release(db_session, job.id) == 2

    again = _claim(db_session, job.id)
    assert len(again) == 2
    assert all(message.status == "sending" for message in again)


def test_a_claim_on_an_empty_job_returns_nothing(db_session, test_user):
    job = _job(db_session, test_user.tenant_id, 0)
    assert _claim(db_session, job.id) == []
