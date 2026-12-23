# A campaign that cannot be queued leaves nothing behind
#
# The class: **rows committed before the thing that makes them mean anything.**
#
# A campaign was written and committed, and only then published to the queue. A
# Redis blip between the two answered 500 and left the job and its messages
# behind, queued, with nothing to run them: retrying made a second job, and the
# first was stuck forever. The message the person saw said the campaign had not
# started; the database said otherwise.
#
# The queue is what makes the rows real, so a failed publish now takes the rows
# with it, gives the day's allowance back, and says plainly that nothing was
# saved.

import uuid

import pytest

from app.core.config import settings
from app.models.bulk import BulkJob, BulkMessage
from app.services import send_quota

pytestmark = pytest.mark.asyncio


def _numbers(count: int):
    return [f"+9199{uuid.uuid4().int % 10**8:08d}" for _ in range(count)]


async def test_a_failed_publish_leaves_no_job_and_no_messages(
    client, auth_headers, db_session, test_user, monkeypatch
):
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 1000)
    from app.core.cache import redis_kwargs
    import redis as redis_lib

    redis_lib.Redis(**redis_kwargs(), decode_responses=True).delete(
        send_quota.quota_key(test_user.tenant_id)
    )

    def no_queue(*args, **kwargs):
        raise ConnectionError("Error 111 connecting to localhost:6379. Connection refused.")

    monkeypatch.setattr("app.api.bulk.process_bulk_whatsapp_job.delay", no_queue)

    before = db_session.query(BulkJob).filter(BulkJob.tenant_id == test_user.tenant_id).count()

    answer = await client.post(
        "/v1/api/bulk/jobs",
        json={
            "channel": "whatsapp",
            "template_name": "offer",
            "language_code": "en_US",
            "components": [],
            "numbers": _numbers(5),
            "emails": [],
        },
        headers=auth_headers,
    )

    assert answer.status_code == 503, answer.text
    assert "nothing was saved" in answer.json()["detail"].lower(), answer.json()

    db_session.expire_all()
    after = db_session.query(BulkJob).filter(BulkJob.tenant_id == test_user.tenant_id).count()
    assert after == before, "the job survived a publish that never happened"
    assert (
        db_session.query(BulkMessage).filter(BulkMessage.tenant_id == test_user.tenant_id).count() == 0
    ), "the queued messages survived a publish that never happened"
    assert send_quota.used(test_user.tenant_id) == 0, "the day kept an allowance for messages that do not exist"
