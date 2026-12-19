# The sweep that issues recurring invoices, as a task rather than a function
#
# The class: the seam nobody exercises. The recurring module has twelve tests
# over the service - pricing, idempotency, refusal and pause, resume, long gaps,
# line edits, isolation, roles, validation, end dates, month clamping - and not
# one of them runs the Celery task that the scheduler actually calls. That task
# is where the walk lives: which workspaces it visits, what happens when one of
# them raises, and what the counts it reports actually mean. A service that is
# perfect and a task that stops at the first broken workspace still leaves every
# other workspace unbilled.
#
# These tests stub the service and the session, because the task's own job is
# the walk and the counting; the issuing itself is covered where it belongs.

import contextlib
from datetime import date

import pytest

from app.services.recurring_invoices import Outcome
from app.tasks import recurring_tasks


class _FakeSession:
    """A session whose only job is to exist for the with-block."""


def _install(monkeypatch, workspaces, run):
    """Point the task at these workspaces and this run function."""

    @contextlib.contextmanager
    def fake_session():
        yield _FakeSession()

    calls = []

    def recording_run(db, tenant_id, today=None):
        calls.append(tenant_id)
        return run(tenant_id)

    monkeypatch.setattr(recurring_tasks, "worker_session", fake_session)
    monkeypatch.setattr(
        recurring_tasks.recurring_invoices,
        "workspaces_with_schedules",
        lambda db: list(workspaces),
    )
    monkeypatch.setattr(recurring_tasks.recurring_invoices, "run", recording_run)
    return calls


def _issued(tenant_id: int) -> Outcome:
    return Outcome(schedule_id=tenant_id * 10, run_on=date(2026, 12, 19), status="issued", invoice_id=tenant_id)


def _skipped(tenant_id: int) -> Outcome:
    return Outcome(schedule_id=tenant_id * 10, run_on=date(2026, 12, 19), status="skipped")


def _failed(tenant_id: int) -> Outcome:
    return Outcome(
        schedule_id=tenant_id * 10,
        run_on=date(2026, 12, 19),
        status="failed",
        detail="No customer address on file.",
    )


def test_it_walks_every_workspace_with_a_schedule(monkeypatch):
    calls = _install(monkeypatch, [4, 7, 9], lambda tenant_id: [_issued(tenant_id)])

    result = recurring_tasks.issue_recurring_invoices()

    assert calls == [4, 7, 9]
    assert result == {"workspaces": 3, "issued": 3, "failed": 0, "skipped": 0}


def test_one_broken_workspace_does_not_stop_the_rest(monkeypatch):
    def run(tenant_id):
        if tenant_id == 7:
            raise RuntimeError("the schedule row is unreadable")
        return [_issued(tenant_id)]

    calls = _install(monkeypatch, [4, 7, 9], run)

    result = recurring_tasks.issue_recurring_invoices()

    # The two healthy workspaces were still billed. A sweep that stops at the
    # first exception leaves every workspace after it unbilled for a day.
    assert calls == [4, 7, 9]
    assert result["issued"] == 2


def test_a_workspace_that_raised_is_counted_as_failed(monkeypatch):
    # The counts are what an operator reads to decide whether the night went
    # well. A workspace that threw is a failure, and a run that reported
    # "workspaces: 3, issued: 2, failed: 0" would say the third one was fine.
    def run(tenant_id):
        if tenant_id == 7:
            raise RuntimeError("the schedule row is unreadable")
        return [_issued(tenant_id)]

    _install(monkeypatch, [4, 7, 9], run)

    result = recurring_tasks.issue_recurring_invoices()

    assert result["failed"] == 1


def test_the_counts_are_the_outcomes_it_ran(monkeypatch):
    outcomes = {
        4: [_issued(4), _skipped(4)],
        7: [_failed(7)],
        9: [_issued(9), _issued(9), _skipped(9)],
    }
    _install(monkeypatch, [4, 7, 9], lambda tenant_id: outcomes[tenant_id])

    result = recurring_tasks.issue_recurring_invoices()

    assert result == {"workspaces": 3, "issued": 3, "failed": 1, "skipped": 2}


def test_a_workspace_with_no_schedule_is_not_visited(monkeypatch):
    # The list is the work. A deploy that swept every workspace would be a
    # deploy that could invent an invoice for a workspace that asked for none.
    calls = _install(monkeypatch, [], lambda tenant_id: [_issued(tenant_id)])

    result = recurring_tasks.issue_recurring_invoices()

    assert calls == []
    assert result == {"workspaces": 0, "issued": 0, "failed": 0, "skipped": 0}
