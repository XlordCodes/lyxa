# tests/integration/test_export_guard.py
"""
An export is capped per workspace per hour, and every one is written down.

The file that leaves the building is a whole customer list. That is a support
agent's Tuesday and it is also what taking the list looks like, so the tests
here check the two things that make the difference: a limit that bites before the
rows are read, and an audit row that says who exported what, with which filters,
and how many rows came back.
"""

import pytest
from httpx import AsyncClient

from app.models.audit import AuditLog
from app.models.crm import Contact
from app.services import export_guard

pytestmark = pytest.mark.asyncio


class FakeRedis:
    """Just the counter command the limiter uses."""

    def __init__(self):
        self.store: dict[str, int] = {}

    def incr(self, key):
        self.store[key] = self.store.get(key, 0) + 1
        return self.store[key]

    def expire(self, key, seconds):
        return True

    def get(self, key):
        # The guard reads the counter before it counts anything, so a refusal
        # costs the workspace nothing.
        return self.store.get(key)


@pytest.fixture
def counter(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr("app.core.cache._sync_client", client)
    return client


@pytest.fixture
def limit(monkeypatch):
    def _set(value: int):
        from app.core.config import settings

        monkeypatch.setattr(settings, "EXPORT_HOURLY_QUOTA", value)

    return _set


def _contact(db, tenant_id: int, owner_id: int) -> Contact:
    import uuid

    row = Contact(
        tenant_id=tenant_id,
        owner_id=owner_id,
        name=f"Export {uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.com",
    )
    db.add(row)
    db.commit()
    return row


async def test_an_export_is_written_down_with_its_row_count(
    client: AsyncClient, db_session, make_workspace_user, headers_for, counter, limit
):
    limit(100)
    me = make_workspace_user()
    _contact(db_session, me.tenant_id, me.id)
    _contact(db_session, me.tenant_id, me.id)

    res = await client.get("/v1/api/contacts/export", headers=headers_for(me))

    assert res.status_code == 200, res.text
    row = (
        db_session.query(AuditLog)
        .filter(AuditLog.tenant_id == me.tenant_id, AuditLog.action == "export")
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert row is not None, "the export left no record"
    assert row.actor_id == me.id
    assert row.changes["dataset"] == "contacts"
    # The header plus one line per contact.
    # The facts live in changes, where a reader of the trail looks.
    assert row.changes["rows"] == len([l for l in res.text.splitlines() if l.strip()]) - 1
    assert row.changes["truncated"] is False


async def test_a_workspace_over_its_hourly_limit_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for, counter, limit
):
    limit(2)
    me = make_workspace_user()

    first = await client.get("/v1/api/contacts/export", headers=headers_for(me))
    second = await client.get("/v1/api/contacts/export", headers=headers_for(me))
    third = await client.get("/v1/api/contacts/export", headers=headers_for(me))

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert third.status_code == 429, third.text
    assert "exports for this hour" in third.json()["detail"]
    assert third.headers.get("Retry-After"), "a refusal has to say when it lifts"


async def test_the_refused_export_is_not_written_down_as_one(
    client: AsyncClient, db_session, make_workspace_user, headers_for, counter, limit
):
    """
    The audit trail counts exports that happened.

    A refused request is not an export, and recording it as one would make the
    trail lie in the other direction: a workspace could look like it exported
    fifty times when it exported two.
    """
    limit(1)
    me = make_workspace_user()

    await client.get("/v1/api/contacts/export", headers=headers_for(me))
    refused = await client.get("/v1/api/contacts/export", headers=headers_for(me))
    assert refused.status_code == 429

    recorded = (
        db_session.query(AuditLog)
        .filter(AuditLog.tenant_id == me.tenant_id, AuditLog.action == "export")
        .count()
    )
    assert recorded == 1


async def test_the_limit_is_per_workspace(
    client: AsyncClient, db_session, make_workspace_user, headers_for, counter, limit
):
    limit(1)
    mine = make_workspace_user()
    theirs = make_workspace_user()

    await client.get("/v1/api/contacts/export", headers=headers_for(mine))
    blocked = await client.get("/v1/api/contacts/export", headers=headers_for(mine))
    other = await client.get("/v1/api/contacts/export", headers=headers_for(theirs))

    assert blocked.status_code == 429
    assert other.status_code == 200, "one workspace spent another's budget"


async def test_a_limit_of_zero_disables_the_cap(
    client: AsyncClient, make_workspace_user, headers_for, counter, limit
):
    limit(0)
    me = make_workspace_user()

    for _ in range(3):
        res = await client.get("/v1/api/contacts/export", headers=headers_for(me))
        assert res.status_code == 200, res.text


async def test_a_missing_counter_allows_the_export(
    client: AsyncClient, make_workspace_user, headers_for, limit, monkeypatch
):
    """
    Redis down means allow, the same call the AI quota makes.

    An export that fails because a cache blipped is worse than the risk the
    limit guards against, and the failure is logged either way.
    """
    limit(1)
    # Both ends of the counter are replaced, not just the one that counts: the
    # guard reads the counter before it builds anything and counts it after, and
    # stubbing only the write left the read talking to a live Redis - which is
    # how this test came to depend on whatever a neighbouring test had left in
    # the cache.
    monkeypatch.setattr(export_guard, "increment_counter_sync", lambda key, ttl: None)
    monkeypatch.setattr(export_guard, "get_counter_sync", lambda key: None)
    me = make_workspace_user()

    for _ in range(2):
        res = await client.get("/v1/api/contacts/export", headers=headers_for(me))
        assert res.status_code == 200, res.text


async def test_the_counter_it_reads_is_what_decides(
    client: AsyncClient, make_workspace_user, headers_for, limit, monkeypatch
):
    """
    The refusal comes from the read, not the write.

    Same request, same limit, and the only difference is what the counter read
    answers: nothing counted allows the export, a full counter refuses it. This
    is the assertion that would have caught the read being uncontrolled.
    """
    limit(1)
    me = make_workspace_user()
    monkeypatch.setattr(export_guard, "increment_counter_sync", lambda key, ttl: None)

    monkeypatch.setattr(export_guard, "get_counter_sync", lambda key: 0)
    allowed = await client.get("/v1/api/contacts/export", headers=headers_for(me))
    assert allowed.status_code == 200, allowed.text

    monkeypatch.setattr(export_guard, "get_counter_sync", lambda key: 1)
    refused = await client.get("/v1/api/contacts/export", headers=headers_for(me))
    assert refused.status_code == 429, refused.text


def test_the_counter_key_is_one_per_workspace_per_hour():
    from datetime import datetime, timezone

    at = datetime(2026, 12, 12, 23, 40, tzinfo=timezone.utc)
    assert export_guard.quota_key(7, at) == export_guard.quota_key(7, at.replace(minute=5))
    assert export_guard.quota_key(7, at) != export_guard.quota_key(8, at)
    assert export_guard.quota_key(7, at) != export_guard.quota_key(7, at.replace(hour=22))


def test_a_job_that_is_not_queued_is_not_built_again(db_session, test_user):
    """
    A retried job, or the same job delivered twice, must not rebuild its file:
    the file it already produced may be downloading, and overwriting it is how a
    customer gets half a spreadsheet.
    """
    from app.models.export_job import ExportJob
    from app.services import export_jobs

    for status in ("running", "completed", "failed"):
        job = ExportJob(
            tenant_id=test_user.tenant_id,
            kind="contacts",
            status=status,
            filters={},
            requested_by=test_user.id,
        )
        db_session.add(job)
        db_session.commit()
        db_session.refresh(job)
        stored_before = job.stored_name
        row_count_before = job.row_count

        export_jobs.run(job.id, db=db_session)

        db_session.refresh(job)
        assert job.status == status, f"a {status} job was rebuilt"
        assert job.stored_name == stored_before
        assert job.row_count == row_count_before


def test_a_queued_job_is_built(db_session, test_user):
    """The guard must not be a wall: a queued job still runs."""
    from app.models.export_job import ExportJob
    from app.services import export_jobs

    job = ExportJob(
        tenant_id=test_user.tenant_id,
        kind="contacts",
        status="queued",
        filters={},
        requested_by=test_user.id,
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    export_jobs.run(job.id, db=db_session)

    db_session.refresh(job)
    assert job.status == "ready", job.status
    assert job.stored_name is not None
    assert job.row_count is not None
