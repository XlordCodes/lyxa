# tests/integration/test_bulk_claim.py
"""
Two workers, one job, every message sent once.

A campaign that is retried, or picked up by a second worker while the first is
still running, must not send a message twice. The claim is what makes that true:
one conditional UPDATE that returns the rows it changed.
"""

import threading

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.config import settings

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
                tenant_id=job.tenant_id,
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


class _RacingSession(Session):
    """
    A session whose UPDATE waits until every worker has done its read.

    A barrier at the start of the thread is not enough: one worker can finish its
    read, its update and its commit before the other has read anything, which is
    a sequence again. This makes both workers arrive at the write with the same
    candidate rows already in hand - the window a conditional UPDATE closes and a
    read-then-mark claim leaves open.
    """

    gate: threading.Barrier | None = None

    def execute(self, statement, *args, **kwargs):  # noqa: D102 - see class note
        if self.gate is not None and getattr(statement, "is_update", False):
            self.gate.wait(timeout=10)
        return super().execute(statement, *args, **kwargs)


def test_two_workers_on_one_job_never_claim_the_same_message(test_user):
    """
    Two workers, two connections, both holding the same candidate rows.

    The other tests in this file call the claim twice on one session, which is a
    sequence: the second call sees what the first committed. Two workers that are
    both still running is the case that sends a message twice, and it only happens
    across two connections. Its own engine, because the suite's has one
    connection and two threads would queue behind it rather than race.
    """
    racing = create_engine(settings.DATABASE_URL, pool_size=4, max_overflow=0)

    try:
        with Session(racing) as setup:
            job = _job(setup, test_user.tenant_id, 120)
            job_id = job.id

        gate = threading.Barrier(2)
        claimed: dict[str, list[int]] = {}
        failures: list[BaseException] = []

        def worker(name: str) -> None:
            try:
                with _RacingSession(bind=racing) as session:
                    session.gate = gate
                    claimed[name] = [message.id for message in _claim(session, job_id)]
            except BaseException as exc:  # noqa: BLE001 - reported below
                failures.append(exc)

        threads = [threading.Thread(target=worker, args=(name,)) for name in ("a", "b")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert not failures, f"a worker raised: {failures!r}"
        assert len(claimed) == 2, f"a worker never finished: {claimed}"

        first, second = set(claimed["a"]), set(claimed["b"])
        # Both workers hold the same candidates, so one of them may legitimately
        # come away with nothing: the conditional UPDATE matches no rows once the
        # other has committed. That is the guard working, not a failure. What has
        # to hold is that the work went to exactly one of them.
        assert first or second, "neither worker claimed anything"
        assert first.isdisjoint(second), (
            f"two workers claimed the same messages: {sorted(first & second)[:5]}"
        )

        with Session(racing) as check:
            rows = check.query(BulkMessage).filter(BulkMessage.job_id == job_id).all()
            sending = {row.id for row in rows if row.status == "sending"}
            assert sending == first | second, "the database disagrees with what the workers hold"
    finally:
        with racing.begin() as cleanup:
            cleanup.execute(text("DELETE FROM bulk_messages WHERE job_id = :job"), {"job": job_id})
            cleanup.execute(text("DELETE FROM bulk_jobs WHERE id = :job"), {"job": job_id})
        racing.dispose()
