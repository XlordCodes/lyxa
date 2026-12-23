# tests/integration/test_send_quota.py
"""
A workspace has a day's worth of messages, and a campaign cannot spend past it.

Every other limit in the product protects a workspace from somebody else. This
one protects the number the workspace sends from. WhatsApp restricts a number
that suddenly sends far more than it usually does, and a restricted number is
the one thing here that trying again does not fix.

The counter is replaced with one that lives in a dict, so the rule is what is
under test: refuse before the job exists, count what the provider took, and
allow everything when the count cannot be kept.
"""

import uuid

import pytest
from fastapi import HTTPException
from httpx import AsyncClient

from app.core.config import settings
from app.models.bulk import BulkJob, BulkMessage
from app.services import send_quota
from app.services.bulk_service import BulkService

pytestmark = pytest.mark.asyncio


class FakeRedis:
    """Just the counter commands the quota uses."""

    def __init__(self):
        self.store: dict[str, int] = {}

    def incr(self, key):
        return self.incrby(key, 1)

    def incrby(self, key, amount=1):
        self.store[key] = self.store.get(key, 0) + amount
        return self.store[key]

    def get(self, key):
        value = self.store.get(key)
        return str(value) if value is not None else None

    def expire(self, key, seconds):
        return True

    def decr(self, key):
        return self.decrby(key, 1)

    def decrby(self, key, amount=1):
        self.store[key] = max(0, self.store.get(key, 0) - amount)
        return self.store[key]


@pytest.fixture
def counter(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr("app.core.cache._sync_client", client)
    return client


def _numbers(count: int):
    return [f"+9197000{i:05d}" for i in range(count)]


def test_a_campaign_that_would_pass_the_day_is_refused(db_session, make_workspace_user, counter):
    me = make_workspace_user()
    counter.store[send_quota.quota_key(me.tenant_id)] = 995

    with pytest.raises(HTTPException) as refused:
        BulkService(db_session).create_job(
            tenant_id=me.tenant_id,
            channel="whatsapp",
            template_name="offer",
            language_code="en_US",
            components=[],
            numbers=_numbers(10),
            emails=[],
        )

    assert refused.value.status_code == 429, refused.value
    assert "995" not in refused.value.detail  # the sentence talks about what is left
    assert "5 left" in refused.value.detail, refused.value.detail
    assert (
        db_session.query(BulkJob).filter(BulkJob.tenant_id == me.tenant_id).count() == 0
    ), "a refused campaign must not leave a job behind"


def test_a_campaign_inside_the_day_is_allowed(db_session, make_workspace_user, counter):
    me = make_workspace_user()
    counter.store[send_quota.quota_key(me.tenant_id)] = 900

    job = BulkService(db_session).create_job(
        tenant_id=me.tenant_id,
        channel="whatsapp",
        template_name="offer",
        language_code="en_US",
        components=[],
        numbers=_numbers(10),
        emails=[],
    )

    assert job.id is not None
    assert (
        db_session.query(BulkMessage).filter(BulkMessage.job_id == job.id).count() == 10
    )


def test_the_day_is_counted_by_what_the_provider_took(
    db_session, make_workspace_user, counter, monkeypatch
):
    """
    A send that failed never left, so it must not spend the allowance.
    """
    me = make_workspace_user()
    from app.models.tenant import Tenant

    workspace = db_session.get(Tenant, me.tenant_id)
    workspace.wa_access_token = "test-token"
    workspace.wa_phone_number_id = f"PNID{uuid.uuid4().hex[:10]}"
    db_session.commit()

    # Consent first: a campaign skips anyone without a recorded yes, and this
    # test is about the counter, not about consent.
    from app.models.crm import Contact
    from app.services.consent_service import ConsentService

    consent = ConsentService(db_session)
    for number in ("+919700000001", "+919700000002"):
        contact = Contact(
            tenant_id=me.tenant_id, owner_id=me.id, name=f"Person {number[-2:]}", phone=number
        )
        db_session.add(contact)
        db_session.commit()
        db_session.refresh(contact)
        consent.record(
            me.tenant_id, contact.id, "whatsapp", "marketing", "granted",
            basis="explicit", source="in_person", wording="Yes, send me offers.", actor_id=me.id,
        )

    # Through the real path: a campaign reserves its list before it writes a
    # row, so the day starts with two messages in it and ends with the one the
    # provider took.
    job = BulkService(db_session).create_job(
        tenant_id=me.tenant_id,
        channel="whatsapp",
        template_name="offer",
        language_code="en_US",
        components=[],
        numbers=["+919700000001", "+919700000002"],
        emails=[],
    )
    assert counter.store.get(send_quota.quota_key(me.tenant_id), 0) == 2, "reserved before the rows"

    import app.services.bulk_service as bulk_module

    sent = []

    def _send(**kwargs):
        if kwargs["to_number"].endswith("2"):
            raise RuntimeError("provider said no")
        sent.append(kwargs["to_number"])
        return {"messages": [{"id": "wamid"}]}

    monkeypatch.setattr(bulk_module.whatsapp_client, "send_template_sync", _send)
    monkeypatch.setattr(bulk_module, "_raise_credential_event", lambda *a, **k: None)

    BulkService(db_session).run_job(job.id)

    assert sent == ["+919700000001"], sent
    counted = counter.store.get(send_quota.quota_key(me.tenant_id), 0)
    assert counted == 1, (
        f"the day counted {counted} sends for one message the provider took; "
        "a failed send must not spend the allowance"
    )


def test_a_quota_of_zero_turns_the_cap_off(db_session, make_workspace_user, counter, monkeypatch):
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 0)
    me = make_workspace_user()
    counter.store[send_quota.quota_key(me.tenant_id)] = 10_000

    job = BulkService(db_session).create_job(
        tenant_id=me.tenant_id,
        channel="whatsapp",
        template_name="offer",
        language_code="en_US",
        components=[],
        numbers=_numbers(5),
        emails=[],
    )

    assert job.id is not None


async def test_the_day_is_the_workspaces_own_day_not_utc(monkeypatch):
    """
    Midnight is the workspace's midnight.

    India is five and a half hours ahead of UTC, so between 18:30 and 24:00 UTC
    it is already tomorrow there. A UTC counter would hand a workspace a fresh
    allowance in the middle of its evening and take it away mid-morning, which
    is the opposite of what a "today" a person reads should do.
    """
    from datetime import datetime, timezone

    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 100)

    before_midnight = datetime(2026, 12, 13, 18, 29, tzinfo=timezone.utc)  # 23:59 IST
    after_midnight = datetime(2026, 12, 13, 18, 31, tzinfo=timezone.utc)   # 00:01 IST, 14 Dec

    assert send_quota.day_key(before_midnight) == "2026-12-13"
    assert send_quota.day_key(after_midnight) == "2026-12-14"
    assert send_quota.quota_key(7, before_midnight) != send_quota.quota_key(7, after_midnight)

    # The reset is to the workspace's midnight, so at 23:59 IST it is a minute away.
    assert send_quota.seconds_until_reset(before_midnight) == 60 + 60


async def test_the_bar_and_the_refusal_agree(db_session, make_workspace_user, counter, monkeypatch):
    """
    The number the screen draws and the number the refusal quotes are one number.

    A bar that says 700 left above a refusal that says 690 left is worse than no
    bar: the person cannot tell which one to believe.
    """
    me = make_workspace_user()
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 10)

    send_quota.record(me.tenant_id, 3)

    bar = send_quota.allowance(me.tenant_id)
    assert bar["limit"] == 10
    assert bar["used"] == 3
    assert bar["remaining"] == 7
    assert bar["percent_used"] == 30
    assert bar["resets_in_seconds"] > 0

    with pytest.raises(HTTPException) as refused:
        send_quota.check(me.tenant_id, 8)
    assert refused.value.status_code == 429
    assert "7 left today" in refused.value.detail


async def test_the_allowance_endpoint_answers_before_a_campaign(
    client: AsyncClient, make_workspace_user, headers_for, counter, monkeypatch
):
    """The bar is readable before anything is built, not only on refusal."""
    me = make_workspace_user(name="Owner")
    headers = headers_for(me)
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 20)
    send_quota.record(me.tenant_id, 5)

    response = await client.get("/v1/api/bulk/quota", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["limit"] == 20
    assert body["used"] == 5
    assert body["remaining"] == 15
    assert body["percent_used"] == 25


def test_a_campaign_the_day_shrank_under_is_stopped_per_message(
    db_session, make_workspace_user, counter, monkeypatch
):
    """
    The over-send half: a campaign accepted into a day that then got smaller.

    A campaign reserves its list when it is created, and that reservation is
    what refuses the next campaign and the hand send: both read the same
    counter, see the reservation, and are turned away. The one way the day can
    shrink underneath a campaign that is already queued is the allowance itself
    going down - an operator lowering SEND_DAILY_QUOTA is how that happens in
    practice. A campaign that then sends its whole list is the over-send the
    reservation cannot catch, because the reservation was true when it was made.

    So the send loop asks the day again before each message and holds the ones
    that no longer fit, with the sentence the person reads next to the bar.
    """
    from app.models.crm import Contact
    from app.models.tenant import Tenant
    from app.services.consent_service import ConsentService

    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 5)
    me = make_workspace_user()
    workspace = db_session.get(Tenant, me.tenant_id)
    workspace.wa_access_token = "test-token"
    workspace.wa_phone_number_id = f"PNID{uuid.uuid4().hex[:10]}"
    db_session.commit()

    numbers = [f"+9198000{i:05d}" for i in range(5)]
    consent = ConsentService(db_session)
    for number in numbers:
        contact = Contact(
            tenant_id=me.tenant_id, owner_id=me.id, name=f"Person {number[-2:]}", phone=number
        )
        db_session.add(contact)
        db_session.commit()
        db_session.refresh(contact)
        consent.record(
            me.tenant_id, contact.id, "whatsapp", "marketing", "granted",
            basis="explicit", source="in_person", wording="Yes, send me offers.",
            actor_id=me.id,
        )

    job = BulkService(db_session).create_job(
        tenant_id=me.tenant_id,
        channel="whatsapp",
        template_name="offer",
        language_code="en_US",
        components=[],
        numbers=numbers,
        emails=[],
    )
    key = send_quota.quota_key(me.tenant_id)
    assert counter.store.get(key, 0) == 5, "the campaign reserved its whole list"

    # The day shrinks underneath the queued campaign, after it was accepted.
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 2)

    import app.services.bulk_service as bulk_module

    sent = []

    def _send(**kwargs):
        sent.append(kwargs["to_number"])
        return {"messages": [{"id": f"wamid.{uuid.uuid4().hex}"}]}

    monkeypatch.setattr(bulk_module.whatsapp_client, "send_template_sync", _send)
    monkeypatch.setattr(bulk_module, "_raise_credential_event", lambda *a, **k: None)

    BulkService(db_session).run_job(job.id)

    assert sent == numbers[:2], (
        f"the campaign sent {len(sent)} messages into a day of 2: {sent}"
    )

    rows = (
        db_session.query(BulkMessage)
        .filter(BulkMessage.job_id == job.id)
        .order_by(BulkMessage.id)
        .all()
    )
    held = [row for row in rows if row.status == "held"]
    assert len(held) == 3, [row.status for row in rows]
    for row in held:
        assert "has 0 left today" in (row.last_error or ""), row.last_error
        assert "not sent" in (row.last_error or ""), row.last_error

    # What the day ends with is what left the building, not what was reserved.
    assert counter.store.get(key, 0) == 2, counter.store.get(key, 0)
