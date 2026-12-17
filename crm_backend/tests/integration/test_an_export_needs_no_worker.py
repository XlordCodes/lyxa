# tests/integration/test_an_export_needs_no_worker.py
"""
An export with no queue behind it.

A job row that nothing picks up is a promise to the person who asked for the
file: the button says it is building, the screen polls for a minute, and then
gives up. The deployment this product ships as has no worker, so the request
that asks for the export builds it, and the person gets a file.

The allowance is part of the same promise: a job that never ran must not cost
the workspace one of its exports for the hour.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.models.crm import Contact
from app.services import export_guard, export_jobs

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def no_worker(monkeypatch):
    """The shipped deployment: no broker, so no worker to hand anything to."""
    monkeypatch.setattr(settings, "EVENT_BUS_BROKER_ENABLED", False)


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


async def test_an_export_with_no_worker_is_built_in_the_request(
    client: AsyncClient, make_workspace_user, headers_for, db_session
):
    me = make_workspace_user()
    names = {f"Asha {uuid.uuid4().hex[:4]}", f"Ravi {uuid.uuid4().hex[:4]}"}
    for name in names:
        _contact(db_session, me.tenant_id, me.id, name)

    res = await client.post(
        "/v1/api/exports/jobs",
        json={"kind": "contacts", "filters": {}},
        headers=headers_for(me),
    )

    assert res.status_code == 201, res.text
    body = res.json()
    assert body["status"] == "ready", body
    assert body["row_count"] == len(names), body

    # The file is really there, and it holds the rows the workspace has.
    download = await client.get(
        f"/v1/api/exports/jobs/{body['id']}/download", headers=headers_for(me)
    )
    assert download.status_code == 200, download.text
    text = download.content.decode()
    for name in names:
        assert name in text, f"{name} is missing from the file"


async def test_a_job_that_cannot_be_queued_does_not_cost_an_export(
    client: AsyncClient, make_workspace_user, headers_for, monkeypatch
):
    me = make_workspace_user()
    monkeypatch.setattr(settings, "EVENT_BUS_BROKER_ENABLED", True)

    counted = {"used": 0}

    def increment(key, expire_seconds, amount=1):
        counted["used"] += amount
        return counted["used"]

    def decrement(key, floor=0):
        counted["used"] = max(floor, counted["used"] - 1)
        return counted["used"]

    monkeypatch.setattr(export_guard, "increment_counter_sync", increment)
    monkeypatch.setattr(export_guard, "get_counter_sync", lambda key: counted["used"])
    monkeypatch.setattr(settings, "EXPORT_HOURLY_QUOTA", 1)

    def refuse(_job_id):
        raise RuntimeError("no broker here")

    monkeypatch.setattr("app.tasks.export_tasks.build_export_job.delay", refuse)

    res = await client.post(
        "/v1/api/exports/jobs",
        json={"kind": "contacts", "filters": {}},
        headers=headers_for(me),
    )

    assert res.status_code == 201, res.text
    body = res.json()
    assert body["status"] == "failed", body
    assert body["error"] == export_jobs.NOT_QUEUED_MESSAGE, body
    # Nothing was built, so the workspace still has its one export for the hour.
    assert counted["used"] == 0, counted


async def test_an_export_that_cannot_be_built_says_so_and_costs_nothing(
    client: AsyncClient, make_workspace_user, headers_for, monkeypatch
):
    me = make_workspace_user()
    monkeypatch.setattr(settings, "EXPORT_HOURLY_QUOTA", 1)
    counted = {"used": 0}
    monkeypatch.setattr(
        export_guard,
        "increment_counter_sync",
        lambda key, expire_seconds, amount=1: counted.__setitem__("used", counted["used"] + amount) or counted["used"],
    )
    monkeypatch.setattr(export_guard, "get_counter_sync", lambda key: counted["used"])

    def explode(_db, _job):
        raise RuntimeError("the rows would not come out")

    monkeypatch.setattr(export_jobs, "build", explode)

    res = await client.post(
        "/v1/api/exports/jobs",
        json={"kind": "contacts", "filters": {}},
        headers=headers_for(me),
    )

    assert res.status_code == 201, res.text
    body = res.json()
    assert body["status"] == "failed", body
    assert body["error"] == export_jobs.FAILED_MESSAGE, body
    assert counted["used"] == 0, counted


async def test_only_an_export_that_happened_costs_an_export(
    client: AsyncClient, make_workspace_user, headers_for, monkeypatch
):
    """
    A refusal is not an export.

    Two exports and one refused request used to leave the counter at three, so a
    workspace paid an hour's allowance for a file it never received.
    """
    me = make_workspace_user()
    monkeypatch.setattr(settings, "EXPORT_HOURLY_QUOTA", 2)
    counted = {"used": 0}

    monkeypatch.setattr(
        export_guard,
        "increment_counter_sync",
        lambda key, expire_seconds, amount=1: counted.__setitem__(
            "used", counted["used"] + amount
        )
        or counted["used"],
    )
    monkeypatch.setattr(export_guard, "get_counter_sync", lambda key: counted["used"])

    for expected in (201, 201):
        res = await client.post(
            "/v1/api/exports/jobs",
            json={"kind": "contacts", "filters": {}},
            headers=headers_for(me),
        )
        assert res.status_code == expected, res.text
        assert res.json()["status"] == "ready", res.text

    refused = await client.post(
        "/v1/api/exports/jobs",
        json={"kind": "contacts", "filters": {}},
        headers=headers_for(me),
    )
    assert refused.status_code == 429, refused.text
    assert counted["used"] == 2, f"a refusal cost an export: {counted}"
