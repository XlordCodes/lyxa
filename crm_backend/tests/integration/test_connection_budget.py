# tests/integration/test_connection_budget.py
"""
The connection arithmetic has to fit before the app starts, not after.

Every API worker and every Celery process opens its own pool, and a pool can
grow to DB_POOL_SIZE + DB_MAX_OVERFLOW. Two processes at the defaults are 60
connections against a database that usually allows 100: three are 90, and four
are a hard outage that reports as "too many clients already".

This is a configuration test rather than a load test. It cannot measure a
deployment it has never seen, so it does the sum for the deployment this one is
configured as, and says which setting to change when the sum does not fit.
"""

import pytest

from app.core.config import settings


def _worst_case_connections() -> int:
    per_process = settings.DB_POOL_SIZE + settings.DB_MAX_OVERFLOW
    return per_process * (settings.API_WORKER_PROCESSES + settings.WORKER_PROCESSES)


def test_the_pools_fit_inside_the_database_limit():
    worst = _worst_case_connections()
    assert worst <= settings.DB_MAX_CONNECTIONS, (
        f"{settings.API_WORKER_PROCESSES} API workers and {settings.WORKER_PROCESSES} "
        f"Celery processes at {settings.DB_POOL_SIZE}+{settings.DB_MAX_OVERFLOW} "
        f"connections each need {worst}, and the database allows "
        f"{settings.DB_MAX_CONNECTIONS}. Lower DB_POOL_SIZE, lower the worker "
        f"counts, or raise DB_MAX_CONNECTIONS."
    )


def test_the_pool_is_big_enough_for_one_process_to_work():
    """A pool of one serialises every request; that is a bug, not a budget."""
    assert settings.DB_POOL_SIZE >= 5, settings.DB_POOL_SIZE


def test_the_overflow_is_bounded():
    """
    Overflow is for bursts, not for steady state.

    A pool that routinely overflows is a pool that is too small, and the
    connections are still held against the database's ceiling either way.
    """
    assert settings.DB_MAX_OVERFLOW <= settings.DB_POOL_SIZE, (
        f"overflow {settings.DB_MAX_OVERFLOW} exceeds the pool "
        f"{settings.DB_POOL_SIZE}; the burst allowance is doing the work"
    )


def test_a_single_process_is_always_within_the_limit():
    """The floor: whatever the deployment counts, one process must fit."""
    per_process = settings.DB_POOL_SIZE + settings.DB_MAX_OVERFLOW
    assert per_process <= settings.DB_MAX_CONNECTIONS, per_process
