# tests/integration/test_tasks_list_order.py
"""
The task list, read the way a person reads it.

Three defects, all visible from the list itself:

- the order was the status column sorted as a word, so "cancelled" and "done"
  both sorted ahead of "open" and finished work sat on top of the work left;
- the list had no skip or limit, so it could only ever be all of it;
- PATCH {"status": "done"} answered 200 and changed nothing, because the update
  schema does not model status and pydantic dropped the field in silence.

The first two are the list's behaviour. The third is the shape of every update
schema in the API, so it is fixed there rather than in one route.
"""

import pytest

pytestmark = pytest.mark.asyncio


async def _task(client, auth_headers, title):
    response = await client.post("/v1/api/tasks", json={"title": title}, headers=auth_headers)
    assert response.status_code in (200, 201), response.text
    return response.json()


async def test_open_work_comes_before_finished_work(client, auth_headers):
    """
    A done task and a cancelled task are created first and must still come after
    the open one. Sorted by the status word they came first, which is the bug.
    """
    open_task = await _task(client, auth_headers, "Still to do")
    done_task = await _task(client, auth_headers, "Already done")
    cancelled_task = await _task(client, auth_headers, "Dropped")

    closed = await client.post(f"/v1/api/tasks/{done_task['id']}/complete", headers=auth_headers)
    assert closed.status_code == 200, closed.text
    dropped = await client.post(f"/v1/api/tasks/{cancelled_task['id']}/cancel", headers=auth_headers)
    assert dropped.status_code == 200, dropped.text

    listed = await client.get("/v1/api/tasks", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    statuses = [row["status"] for row in listed.json()]

    assert statuses[0] == "open", f"finished work led the list: {statuses}"
    assert statuses == ["open", "done", "cancelled"], statuses
    assert listed.json()[0]["id"] == open_task["id"]


async def test_the_list_pages_and_reports_the_whole_total(client, auth_headers):
    for index in range(3):
        await _task(client, auth_headers, f"Paged {index}")

    first = await client.get("/v1/api/tasks", params={"skip": 0, "limit": 2}, headers=auth_headers)
    assert first.status_code == 200, first.text
    assert len(first.json()) == 2
    assert first.headers.get("x-total-count") == "3", dict(first.headers)

    second = await client.get("/v1/api/tasks", params={"skip": 2, "limit": 2}, headers=auth_headers)
    assert len(second.json()) == 1
    first_ids = {row["id"] for row in first.json()}
    second_ids = {row["id"] for row in second.json()}
    assert not (first_ids & second_ids), "the second page repeated the first"


async def test_a_status_patch_is_refused_rather_than_ignored(client, auth_headers):
    """
    Status moves through complete and cancel, which mean something. A PATCH that
    names it must say so rather than answering 200 and changing nothing.
    """
    task = await _task(client, auth_headers, "Status by patch")

    refused = await client.patch(f"/v1/api/tasks/{task['id']}", json={"status": "done"}, headers=auth_headers)
    assert refused.status_code == 422, f"{refused.status_code} {refused.text}"

    unchanged = await client.get(f"/v1/api/tasks/{task['id']}", headers=auth_headers)
    assert unchanged.json()["status"] == "open"

    # A field it does model still applies, so the refusal is about the field and
    # not about PATCH.
    renamed = await client.patch(f"/v1/api/tasks/{task['id']}", json={"title": "Renamed"}, headers=auth_headers)
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["title"] == "Renamed"
