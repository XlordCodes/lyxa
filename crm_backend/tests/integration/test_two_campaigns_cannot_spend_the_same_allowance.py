# Two campaigns cannot spend the same allowance
#
# The class: **a limit read before the thing it limits is written.**
#
# The daily cap checked the counter and then let the caller write. Two campaigns
# created at the same moment both read the same number, both found room, and both
# were accepted - two 600-message campaigns under a 1,000 allowance - while the
# quota screen said used 0, because nothing had been sent yet. The allowance was
# a rule about the past.
#
# Now the count happens first and the refusal after: INCRBY is atomic, so two
# creators serialise on the counter, queued messages count as used from the
# moment the job exists, and a campaign that never leaves gives its reservation
# back.

import threading
import uuid

import pytest
import redis as redis_lib

from app.core.cache import redis_kwargs
from app.core.config import settings
from app.services import send_quota
from app.services.bulk_service import BulkService

pytestmark = pytest.mark.asyncio


def _numbers(count: int):
    return [f"+9198{uuid.uuid4().int % 10**8:08d}" for _ in range(count)]


@pytest.fixture
def allowance(monkeypatch, make_workspace_user):
    """
    A workspace allowed 1,000 messages today, on a counter of its own.

    The counter lives in Redis and outlives a rolled-back test, so it is cleared
    before and after: a run that inherited the last one would start the day with
    somebody else's messages in it.
    """
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 1000)
    me = make_workspace_user()
    client = redis_lib.Redis(**redis_kwargs(), decode_responses=True)
    client.delete(send_quota.quota_key(me.tenant_id))
    yield me
    client.delete(send_quota.quota_key(me.tenant_id))


def test_two_campaigns_created_at_once_cannot_both_take_the_day(allowance):
    """
    The finding itself: eight creators, 600 messages each, one allowance.

    Exactly one gets in. Not two, and not eight: the second refusal has to see
    the first reservation, which only happens if the count is taken before the
    decision rather than after it.
    """
    from fastapi import HTTPException

    tenant_id = allowance.tenant_id
    started = threading.Barrier(8)
    outcomes = []
    lock = threading.Lock()

    def reserve():
        started.wait(timeout=10)
        try:
            send_quota.reserve(tenant_id, 600)
            result = "accepted"
        except HTTPException as refused:
            result = refused.status_code
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=reserve) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert outcomes.count("accepted") == 1, outcomes
    assert outcomes.count(429) == 7, outcomes
    assert send_quota.used(tenant_id) == 600, "the day holds the reservation, not eight of them"


async def test_a_queued_campaign_counts_against_the_day(db_session, allowance):
    """
    The other half of the finding: the quota screen said used 0 with 1,200
    messages queued. A queued message is a message the workspace has committed
    to sending, so it is spent from the moment the job exists.
    """
    me = allowance
    job = BulkService(db_session).create_job(
        tenant_id=me.tenant_id,
        channel="whatsapp",
        template_name="offer",
        language_code="en_US",
        components=[],
        numbers=_numbers(600),
        emails=[],
    )
    assert job.id is not None

    # The screen reads the same counter the refusal does.
    body = send_quota.allowance(me.tenant_id)
    assert body["used"] == 600, body
    assert body["remaining"] == 400, body


async def test_a_refused_campaign_costs_nothing(db_session, allowance):
    """A refusal gives the reservation back, so the day is not spent by trying."""
    from fastapi import HTTPException

    me = allowance
    send_quota.reserve(me.tenant_id, 900)
    assert send_quota.used(me.tenant_id) == 900

    with pytest.raises(HTTPException):
        BulkService(db_session).create_job(
            tenant_id=me.tenant_id,
            channel="whatsapp",
            template_name="offer",
            language_code="en_US",
            components=[],
            numbers=_numbers(200),
            emails=[],
        )

    assert send_quota.used(me.tenant_id) == 900, "the refused 200 were given back"

class CounterThatWatches:
    """
    A counter that counts how many times it was read.

    The defect was an order of operations: read, decide, then write. A threaded
    test cannot prove the order - the race window is microseconds and the
    scheduler usually closes it - and an exception in the read path is swallowed
    by the counter's own "Redis down means allow" handling, so it proves nothing
    either. Counting the reads does: the decision must come from the increment,
    so a correct cap reads the counter zero times.
    """

    def __init__(self):
        self.store = {}
        self.reads = 0

    def get(self, key):
        self.reads += 1
        value = self.store.get(key)
        return str(value) if value is not None else None

    def incr(self, key):
        return self.incrby(key, 1)

    def incrby(self, key, amount=1):
        self.store[key] = self.store.get(key, 0) + amount
        return self.store[key]

    def decr(self, key):
        return self.decrby(key, 1)

    def decrby(self, key, amount=1):
        self.store[key] = max(0, self.store.get(key, 0) - amount)
        return self.store[key]

    def expire(self, key, seconds):
        return True


def test_the_decision_comes_from_the_increment_not_a_read(monkeypatch, make_workspace_user):
    """The order itself: write, then compare. Never read and hope."""
    from fastapi import HTTPException

    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 1000)
    counter = CounterThatWatches()
    monkeypatch.setattr("app.core.cache._sync_client", counter)
    me = make_workspace_user()

    send_quota.reserve(me.tenant_id, 600)
    with pytest.raises(HTTPException) as refused:
        send_quota.reserve(me.tenant_id, 600)
    assert refused.value.status_code == 429
    assert "400 left" in refused.value.detail, refused.value.detail
    assert counter.store[send_quota.quota_key(me.tenant_id)] == 600, "the refusal was given back"
    assert counter.reads == 0, (
        f"the cap read the counter {counter.reads} time(s) to decide; it must decide on the "
        "value its own increment produced, or two creators read the same number and both pass"
    )
