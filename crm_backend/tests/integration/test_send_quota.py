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
            basis="explicit", wording="Yes, send me offers.", actor_id=me.id,
        )

    job = BulkJob(tenant_id=me.tenant_id, template_name="offer", language_code="en_US")
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)
    db_session.add_all([
        BulkMessage(job_id=job.id, to_number="+919700000001", status="pending"),
        BulkMessage(job_id=job.id, to_number="+919700000002", status="pending"),
    ])
    db_session.commit()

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
