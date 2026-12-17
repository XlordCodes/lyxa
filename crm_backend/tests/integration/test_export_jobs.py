# tests/integration/test_export_jobs.py
"""
An export built in the background, and the file it leaves behind.

Three things have to hold. The route must answer before any rows are read, so a
big workspace does not hold a connection open. The worker must write exactly the
rows the caller's filters describe, in their workspace only. And the download
must be the only way to the file: another workspace gets nothing, a job that is
not ready gets nothing, and an expired job is gone.

The worker is run directly in these tests. The queue is a MagicMock in the test
settings, so calling the task body is what "the worker got to it" means here.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.models.crm import Contact, Lead
from app.models.export_job import ExportJob
from app.services import export_jobs

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def a_worker_exists(monkeypatch):
    """
    These tests are about the queued path, so they say there is a worker.

    Without the flag the route builds the file in the request - which is what a
    single instance does, and what test_an_export_needs_no_worker.py covers.
    """
    from app.core.config import settings

    monkeypatch.setattr(settings, "EVENT_BUS_BROKER_ENABLED", True)


def _lead(db, tenant_id: int, owner_id: int, status: str = "new") -> Lead:
    row = Lead(
        tenant_id=tenant_id,
        name=f"Lead {uuid.uuid4().hex[:6]}",
        owner_id=owner_id,
        status=status,
    )
    db.add(row)
    db.commit()
    return row


def _contact(db, tenant_id: int, owner_id: int, name: str) -> Contact:
    row = Contact(
        tenant_id=tenant_id,
        owner_id=owner_id,
        name=name,
        email=f"{uuid.uuid4().hex[:8]}@example.com",
    )
    db.add(row)
    db.commit()
    return row


async def _start(client, user, headers_for, kind: str = "contacts", filters=None):
    return await client.post(
        "/v1/api/exports/jobs",
        json={"kind": kind, "filters": filters},
        headers=headers_for(user),
    )


async def test_starting_an_export_queues_a_job(client: AsyncClient, make_workspace_user, headers_for, mock_celery_tasks):
    me = make_workspace_user()

    res = await _start(client, me, headers_for)

    assert res.status_code == 201, res.text
    body = res.json()
    assert body["status"] == "queued", body
    assert body["kind"] == "contacts", body
    assert body["row_count"] is None, body
    # The id the worker will be handed is the row the screen is now polling.
    mock_celery_tasks["export"].assert_called_once_with(body["id"])


async def test_the_worker_writes_the_file_the_download_route_serves(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    other = make_workspace_user(name="Someone Else")
    _contact(db_session, me.tenant_id, me.id, "Maya Fernandes")
    _contact(db_session, other.tenant_id, other.id, "Theirs")

    started = await _start(client, me, headers_for)
    job_id = started.json()["id"]

    export_jobs.run(job_id, db_session)

    status_res = await client.get(f"/v1/api/exports/jobs/{job_id}", headers=headers_for(me))
    assert status_res.status_code == 200, status_res.text
    status_body = status_res.json()
    assert status_body["status"] == "ready", status_body
    assert status_body["row_count"] == 1, status_body
    assert status_body["truncated"] is False, status_body
    assert status_body["byte_size"] and status_body["byte_size"] > 0, status_body
    assert status_body["expires_at"], status_body

    download = await client.get(
        f"/v1/api/exports/jobs/{job_id}/download", headers=headers_for(me)
    )
    assert download.status_code == 200, download.text
    assert "text/csv" in download.headers["content-type"], download.headers
    assert download.headers["content-disposition"].startswith("attachment;"), download.headers
    lines = [line for line in download.text.splitlines() if line.strip()]
    assert lines[0].startswith("id,name,email"), lines
    assert "Maya Fernandes" in download.text, download.text
    assert "Theirs" not in download.text, "another workspace's row leaked into the file"


async def test_another_workspace_can_neither_read_nor_download(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    other = make_workspace_user(name="Someone Else")
    _contact(db_session, me.tenant_id, me.id, "Maya Fernandes")

    job_id = (await _start(client, me, headers_for)).json()["id"]
    export_jobs.run(job_id, db_session)

    for path in (
        f"/v1/api/exports/jobs/{job_id}",
        f"/v1/api/exports/jobs/{job_id}/download",
    ):
        res = await client.get(path, headers=headers_for(other))
        assert res.status_code == 404, (path, res.status_code, res.text)


async def test_a_job_that_is_not_ready_cannot_be_downloaded(
    client: AsyncClient, make_workspace_user, headers_for
):
    me = make_workspace_user()
    job_id = (await _start(client, me, headers_for)).json()["id"]

    res = await client.get(
        f"/v1/api/exports/jobs/{job_id}/download", headers=headers_for(me)
    )

    assert res.status_code == 409, (res.status_code, res.text)


async def test_an_expired_export_is_gone(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _contact(db_session, me.tenant_id, me.id, "Maya Fernandes")
    job_id = (await _start(client, me, headers_for)).json()["id"]
    export_jobs.run(job_id, db_session)

    job = db_session.query(ExportJob).filter(ExportJob.id == job_id).first()
    job.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    res = await client.get(
        f"/v1/api/exports/jobs/{job_id}/download", headers=headers_for(me)
    )
    assert res.status_code == 410, (res.status_code, res.text)


async def test_a_build_that_fails_keeps_a_sentence_and_no_file(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    me = make_workspace_user()
    job_id = (await _start(client, me, headers_for)).json()["id"]

    def boom(db, job):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(export_jobs, "build", boom)
    export_jobs.run(job_id, db_session)

    job = db_session.query(ExportJob).filter(ExportJob.id == job_id).first()
    db_session.refresh(job)
    assert job.status == "failed", job.status
    assert job.error and "try again" in job.error.lower(), job.error
    assert job.stored_name is None, "a failed job must not leave a file behind"

    res = await client.get(
        f"/v1/api/exports/jobs/{job_id}/download", headers=headers_for(me)
    )
    assert res.status_code == 409, (res.status_code, res.text)


async def test_the_export_follows_the_filters_it_was_asked_with(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _contact(db_session, me.tenant_id, me.id, "Maya Fernandes")
    _contact(db_session, me.tenant_id, me.id, "Someone Else")

    job_id = (await _start(client, me, headers_for, filters={"q": "Maya"})).json()["id"]
    export_jobs.run(job_id, db_session)

    download = await client.get(
        f"/v1/api/exports/jobs/{job_id}/download", headers=headers_for(me)
    )
    assert download.status_code == 200, download.text
    assert "Maya Fernandes" in download.text, download.text
    assert "Someone Else" not in download.text, download.text


async def test_a_lead_export_needs_the_leads_module(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.services import module_service

    me = make_workspace_user()
    module_service.set_module(
        db_session, me.tenant_id, "leads", False, user_id=me.id
    )

    res = await _start(client, me, headers_for, kind="leads")

    assert res.status_code == 403, (res.status_code, res.text)


async def test_an_unknown_kind_is_refused(client: AsyncClient, make_workspace_user, headers_for):
    me = make_workspace_user()

    res = await _start(client, me, headers_for, kind="salaries")

    assert res.status_code == 422, (res.status_code, res.text)


async def test_starting_an_export_needs_a_session(client: AsyncClient):
    res = await client.post("/v1/api/exports/jobs", json={"kind": "contacts"})
    assert res.status_code == 401, res.status_code


async def test_the_daily_sweep_deletes_the_file_and_keeps_the_record(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.tasks.retention_tasks import sweep_expired_exports

    me = make_workspace_user()
    _contact(db_session, me.tenant_id, me.id, "Maya Fernandes")
    job_id = (await _start(client, me, headers_for)).json()["id"]
    export_jobs.run(job_id, db_session)

    job = db_session.query(ExportJob).filter(ExportJob.id == job_id).first()
    db_session.refresh(job)
    path = export_jobs.path_for(job)
    assert path is not None and path.exists(), "the worker should have written a file"

    job.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    swept = sweep_expired_exports(db_session)

    assert swept["exports"] == 1, swept
    assert not path.exists(), "the file should be gone from disk"
    db_session.refresh(job)
    assert job.stored_name is None, "the row should no longer point at a file"
    assert job.row_count == 1, "the record of what was exported should stay"


async def test_a_lead_export_takes_one_status_as_the_screen_sends_it(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """The screen sends statuses as a bare string when one status is picked."""
    me = make_workspace_user()
    _lead(db_session, me.tenant_id, me.id, status="new")
    _lead(db_session, me.tenant_id, me.id, status="contacted")

    job_id = (
        await _start(client, me, headers_for, kind="leads", filters={"statuses": "new"})
    ).json()["id"]
    export_jobs.run(job_id, db_session)

    download = await client.get(
        f"/v1/api/exports/jobs/{job_id}/download", headers=headers_for(me)
    )
    assert download.status_code == 200, download.text
    lines = [line for line in download.text.splitlines() if line.strip()]
    assert len(lines) == 2, download.text  # header + the one new lead
    assert lines[1].split(",")[4] == "new", download.text


async def test_a_queue_that_is_down_says_so_on_the_row(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    """A job nothing will pick up must not sit in "queued" for ever."""
    me = make_workspace_user()

    def no_queue(job_id):
        raise RuntimeError("no connection to the queue")

    monkeypatch.setattr("app.tasks.export_tasks.build_export_job.delay", no_queue)

    res = await _start(client, me, headers_for)

    assert res.status_code == 201, res.text
    body = res.json()
    assert body["status"] == "failed", body
    assert body["error"] and "queue" in body["error"].lower(), body
    row = db_session.query(ExportJob).filter(ExportJob.id == body["id"]).first()
    db_session.refresh(row)
    assert row.status == "failed", row.status
