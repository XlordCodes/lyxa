# tests/unit/test_a_task_failure_reaches_a_count.py
"""
A task failure has to reach a count, a row, or a value somebody reads.

Twice tonight a background job caught a broad exception, logged it and carried
on: the recurring sweep reported "failed: 0" for a workspace where a retainer was
never invoiced, and the service under it dropped the schedule entirely. The log
had it; the number an operator trusts did not. So this file walks the rest of the
task layer and pins, for each broad catch, where its failure ends up.

The stubs are the point: these tasks' own job is the walk and the counting, and
the work they walk is covered where it belongs.
"""
import contextlib

import pytest

from app.tasks import ai_tasks, dunning_tasks, scheduler


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *args, **kwargs):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None


class _Session:
    """A session that records what was committed and rolled back."""

    def __init__(self, rows=()):
        self.rows = list(rows)
        self.commits = 0
        self.rollbacks = 0

    def query(self, *args, **kwargs):
        return _Query(self.rows)

    def get(self, model, row_id):
        for row in self.rows:
            if getattr(row, "id", None) == row_id:
                return row
        return None

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class _Job:
    def __init__(self, job_id, channel="whatsapp"):
        self.id = job_id
        self.channel = channel
        self.status = "scheduled"


def _session_factory(session):
    @contextlib.contextmanager
    def fake_session():
        yield session

    return fake_session


# --------------------------------------------------------------- scheduler


def test_a_dispatch_that_fails_is_counted_and_the_job_stops_saying_queued(monkeypatch):
    """
    The row is moved to "queued" before the dispatch, and nothing picks up
    "queued" again. So a dispatch that threw left a campaign that will never send
    looking exactly like one that is about to - for ever, with only a log line
    to say otherwise.
    """
    job = _Job(41)
    session = _Session([job])
    monkeypatch.setattr(scheduler, "worker_session", lambda: session)
    # The reaper has its own file; here the question is what the dispatch does.
    monkeypatch.setattr(
        scheduler.bulk_service, "reap_stuck_campaigns", lambda db, now=None: []
    )

    def boom(*args, **kwargs):
        raise RuntimeError("the broker is down")

    monkeypatch.setattr(scheduler.process_bulk_whatsapp_job, "delay", boom, raising=False)

    result = scheduler.check_scheduled_jobs()

    assert result["dispatched"] == 0
    assert result["failed"] == 1, "a dispatch that failed was not counted"
    assert job.status == "failed", "the job still claims it is about to send"


def test_a_dispatch_that_works_is_counted(monkeypatch):
    job = _Job(42)
    session = _Session([job])
    monkeypatch.setattr(scheduler, "worker_session", lambda: session)
    monkeypatch.setattr(
        scheduler.bulk_service, "reap_stuck_campaigns", lambda db, now=None: []
    )
    monkeypatch.setattr(
        scheduler.process_bulk_whatsapp_job, "delay", lambda job_id: None, raising=False
    )

    result = scheduler.check_scheduled_jobs()

    assert result == {"dispatched": 1, "failed": 0, "crashed": False, "reaped": 0}
    assert job.status == "queued"


# ----------------------------------------------------------------- dunning


def test_a_workspace_that_throws_is_counted_failed(monkeypatch):
    """
    The same defect the recurring sweep had: one workspace raised, the sweep
    skipped it, and the counts said nothing failed.
    """
    session = _Session([])
    monkeypatch.setattr(dunning_tasks, "worker_session", _session_factory(session))
    monkeypatch.setattr(dunning_tasks.dunning, "workspaces_with_dunning", lambda db: [7])

    def boom(db, tenant_id, now):
        raise RuntimeError("the invoice table is unreadable")

    monkeypatch.setattr(dunning_tasks.dunning, "run", boom)

    result = dunning_tasks.send_invoice_reminders()

    assert result["workspaces"] == 1
    assert result["failed"] == 1, "a workspace that threw was counted as nothing"


# ----------------------------------------------------------------- ai_tasks


class _Message:
    id = 5
    text = "Please send the invoice."
    tenant_id = 1


def _ai_session(monkeypatch):
    session = _Session([_Message()])
    monkeypatch.setattr(ai_tasks, "worker_session", lambda: session)
    return session


def test_a_sentiment_failure_is_reported_rather_than_only_logged(monkeypatch):
    """
    The column is empty either way - never processed, or tried and failed - so
    the outcome has to be reported somewhere a person reads.
    """
    _ai_session(monkeypatch)

    class _Sentiment:
        def __init__(self, db):
            pass

        def analyze_and_store(self, message_id):
            raise RuntimeError("the model is unavailable")

    class _Embedding:
        def __init__(self, db):
            pass

        def embed_one(self, text, tenant_id=None):
            return [0.0], "test-model", 1

        def store_source_embedding(self, **kwargs):
            return None

    monkeypatch.setattr(ai_tasks, "SentimentService", _Sentiment)
    monkeypatch.setattr(ai_tasks, "EmbeddingService", _Embedding)

    result = ai_tasks.process_message_ai(5)

    assert result["sentiment"] == "failed"
    assert result["embedding"] == "stored"
    assert result["status"] == "done"


def test_a_retry_is_not_swallowed_by_the_catch_all(monkeypatch):
    """
    ``self.retry`` raises, and the catch-all that reports a critical failure was
    catching it: the embedding path asked to run again and was told instead that
    the task had failed, so it ran once and never again.

    The count of attempts is the evidence, not the final state: with the catch-all
    swallowing the retry the embedding is tried once, and with it the task tries
    again until it runs out of retries.
    """
    _ai_session(monkeypatch)
    attempts = []

    class _Sentiment:
        def __init__(self, db):
            pass

        def analyze_and_store(self, message_id):
            return "neutral"

    class _Embedding:
        def __init__(self, db):
            pass

        def embed_one(self, text, tenant_id=None):
            attempts.append(text)
            raise RuntimeError("the embedding API is unavailable")

    monkeypatch.setattr(ai_tasks, "SentimentService", _Sentiment)
    monkeypatch.setattr(ai_tasks, "EmbeddingService", _Embedding)

    # apply() runs the task the way a worker does, including its retries.
    ai_tasks.process_message_ai.apply(args=[5])

    assert len(attempts) > 1, (
        "the embedding asked to run again and the catch-all turned it into a failure, "
        "so it was never retried"
    )
