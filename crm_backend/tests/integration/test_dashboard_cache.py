# tests/integration/test_dashboard_cache.py
"""
The dashboard is computed once a minute per workspace, not once per open.

Six counting queries per load is fine once and wasteful when a workspace leaves
the screen open. The rules that matter: a repeat inside the window does not
recompute, another workspace never sees this one's numbers, a stale entry is
computed again, and a failure is not cached.
"""

import pytest

from app.services import dashboard_cache

def test_a_second_open_inside_the_window_does_not_compute_again():
    dashboard_cache.clear()
    calls = []

    def compute():
        calls.append(1)
        return {"total_contacts": 42}

    assert dashboard_cache.cached(7, compute) == {"total_contacts": 42}
    assert dashboard_cache.cached(7, compute) == {"total_contacts": 42}
    assert len(calls) == 1


def test_another_workspace_does_not_get_this_ones_numbers():
    dashboard_cache.clear()
    first = dashboard_cache.cached(1, lambda: {"total_contacts": 1})
    second = dashboard_cache.cached(2, lambda: {"total_contacts": 2})
    assert first == {"total_contacts": 1}
    assert second == {"total_contacts": 2}
    assert dashboard_cache.cached(1, lambda: {"total_contacts": 999}) == {"total_contacts": 1}


def test_an_expired_entry_is_computed_again(monkeypatch):
    dashboard_cache.clear()
    clock = [1000.0]
    monkeypatch.setattr(dashboard_cache.time, "monotonic", lambda: clock[0])
    calls = []

    def compute():
        calls.append(1)
        return {"n": len(calls)}

    dashboard_cache.cached(3, compute, ttl=60)
    clock[0] += 59
    dashboard_cache.cached(3, compute, ttl=60)
    assert len(calls) == 1
    clock[0] += 2
    assert dashboard_cache.cached(3, compute, ttl=60) == {"n": 2}
    assert len(calls) == 2


def test_a_failure_is_not_cached():
    dashboard_cache.clear()

    def boom():
        raise RuntimeError("the database went away")

    with pytest.raises(RuntimeError):
        dashboard_cache.cached(4, boom)
    assert dashboard_cache.cached(4, lambda: {"ok": True}) == {"ok": True}


@pytest.mark.asyncio
async def test_the_endpoint_answers_the_same_numbers_twice(client, auth_headers, monkeypatch):
    """
    The route goes through the cache, and the second call inside the window does
    not run the queries again.
    """
    dashboard_cache.clear()
    first = await client.get("/v1/api/analytics/dashboard/kpis", headers=auth_headers)
    assert first.status_code == 200, first.text

    calls = []
    real_cached = dashboard_cache.cached

    def counting_cached(tenant_id, compute, **kwargs):
        calls.append(tenant_id)
        return real_cached(tenant_id, compute, **kwargs)

    monkeypatch.setattr(dashboard_cache, "cached", counting_cached)
    second = await client.get("/v1/api/analytics/dashboard/kpis", headers=auth_headers)
    assert second.status_code == 200, second.text
    assert second.json() == first.json()
    assert len(calls) == 1
