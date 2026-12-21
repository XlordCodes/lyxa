# tests/integration/test_a_worker_session_is_cross_tenant.py
"""
A worker's session is allowed to cross tenants, and a request's is not.

This exists because a worker that cannot see its own row looks exactly like a
worker that never ran: the task returns "Not Found", the row it was handed stays
pending, and nothing in the log says which happened. That is how the inbound
media worker test failed three hosted runs in a row without naming anything.

The permission is one flag, set in one place, and it is what the RLS setting is
built from - so it is pinned here rather than assumed from the code.
"""

from app.core.rls import TENANT_BYPASS
from app.database import CROSS_TENANT_SESSION, tenant_setting_for, worker_session


def test_a_worker_session_declares_the_bypass():
    session = worker_session()
    try:
        assert session.info.get(CROSS_TENANT_SESSION) is True, (
            "a worker is handed a job id and nothing else, so its session must say "
            "it crosses tenants"
        )
        assert tenant_setting_for(session) == TENANT_BYPASS, (
            "the flag is the permission: without it the policy matches nothing and "
            "the worker silently finds no row"
        )
    finally:
        session.close()


def test_a_session_without_the_flag_and_without_a_tenant_reads_nothing():
    """Empty is not a fourth way of saying everything."""

    class _PlainSession:
        info: dict = {}

    assert tenant_setting_for(_PlainSession()) == "", (
        "a session that resolved no tenant must match no rows rather than all of them"
    )
