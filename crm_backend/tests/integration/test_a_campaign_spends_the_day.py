# tests/integration/test_a_campaign_spends_the_day.py
"""
The daily cap had a door it was not watching: the campaigns screen.

`SEND_DAILY_QUOTA` is the workspace's allowance of messages a day, and it exists
because a WhatsApp number that suddenly sends far more than usual is the pattern
Meta's quality rating reacts to - the one asset in this product that cannot be
recovered by trying again. The old bulk route reserved the allowance before it
wrote anything. The campaigns screen, which is the only way a person builds a
campaign now, wrote its rows straight to the table: a workspace with a
thousand-message day could queue ten thousand from that screen and nothing said
no.

The other half is the release. A run gives back the part of the day its unsent
messages held, and it was giving it back whether or not anything had been
reserved - so a campaign built here made the day shorter than the workspace had
really spent, and the count that the cap is enforced against drifted down every
time a campaign held or failed a row.

What is pinned here:

- a campaign the day cannot hold is refused before anything is written, with the
  sentence every other door uses;
- a campaign reserves the messages that will be attempted, not the rows that
  were written, because a recipient skipped for consent never reaches the
  provider;
- a run gives the day back exactly what never left - including a row skipped
  during the run, which was reserved at creation and never sent.
"""

import uuid

import pytest
import redis as redis_lib
from fastapi import HTTPException
from httpx import AsyncClient
from unittest.mock import MagicMock

from app.core.cache import redis_kwargs
from app.core.config import settings
from app.models.bulk import BulkJob, BulkMessage
from app.models.crm import Contact
from app.models.whatsapp_template import WhatsAppTemplate
from app.services import send_quota
from app.services.bulk_service import BulkService
from app.services.consent_service import ConsentService

pytestmark = pytest.mark.asyncio

BODY = {
    "type": "BODY",
    "text": "Hi {{1}}, your order {{2}} is ready.",
    "example": {"body_text": [["Asha", "A-1024"]]},
}


@pytest.fixture
def workspace(test_workspace, db_session):
    tenant, _roles = test_workspace
    tenant.wa_phone_number_id = "109900000000001"
    tenant.wa_access_token = "EAAG_test"
    tenant.wa_business_account_id = "109900000000002"
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


@pytest.fixture
def approved_template(db_session, workspace, test_user):
    row = WhatsAppTemplate(
        tenant_id=workspace.id,
        name="order_ready",
        language="en_US",
        category="UTILITY",
        status="APPROVED",
        components=[BODY],
        created_by=test_user.id,
    )
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    return row


@pytest.fixture
def day(monkeypatch, workspace):
    """A day counted from zero for this workspace: the Redis key outlives a test."""
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 100)
    redis_lib.Redis(**redis_kwargs(), decode_responses=True).delete(
        send_quota.quota_key(workspace.id)
    )
    return workspace


def _contact(db_session, tenant_id: int, owner_id: int, name: str, consent: bool = True):
    # A number of its own per run: the per-contact throttle's window outlives a
    # rolled-back test, and a fixed number makes the second run fail on the
    # throttle instead of on the thing under test.
    phone = f"+9198{uuid.uuid4().int % 10**8:08d}"
    contact = Contact(tenant_id=tenant_id, name=name, phone=phone, owner_id=owner_id)
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    if consent:
        ConsentService(db_session).record(
            tenant_id, contact.id, "whatsapp", "marketing", "granted",
            basis="explicit", source="in_person", wording="Text me offers",
        )
    return contact


async def _segment(client, auth_headers, name="Everyone"):
    res = await client.post(
        "/v1/api/segments",
        json={
            "name": name,
            "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
        },
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _campaign_body(segment_id: int, name="March offer"):
    return {
        "name": name,
        "channel": "whatsapp",
        "segment_id": segment_id,
        "template_name": "order_ready",
        "personalisation": ["{first_name|there}", "A-1024"],
    }


async def test_a_campaign_the_day_cannot_hold_is_refused_before_anything_is_written(
    client: AsyncClient, auth_headers, db_session, day, approved_template, test_user, monkeypatch
):
    """
    Two people, one message of allowance: refused at the door.

    Before the fix this campaign was accepted, ten thousand messages could be
    queued on a thousand-message day, and the allowance bar still read zero used.
    """
    monkeypatch.setattr(settings, "SEND_DAILY_QUOTA", 1)
    queued = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", queued)
    _contact(db_session, day.id, test_user.id, "Asha")
    _contact(db_session, day.id, test_user.id, "Bala")
    segment_id = await _segment(client, auth_headers)

    res = await client.post(
        "/v1/api/campaigns", json=_campaign_body(segment_id), headers=auth_headers
    )

    assert res.status_code == 429, res.text
    detail = res.json()["detail"]
    assert "can send 1 messages a day" in detail, detail
    assert "would send 2" in detail, detail
    assert db_session.query(BulkJob).filter(BulkJob.tenant_id == day.id).count() == 0, (
        "a refused campaign left a job row behind"
    )
    assert send_quota.used(day.id) == 0
    queued.assert_not_called()


async def test_a_campaign_reserves_what_it_will_attempt(
    client: AsyncClient, auth_headers, db_session, day, approved_template, test_user, monkeypatch
):
    """
    Two people can be messaged and one has not agreed: the day is charged two.

    Reserving every row would spend the day on messages that were never going to
    leave, and the person would see their allowance shrink for people the screen
    already told them it would skip.
    """
    queued = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", queued)
    _contact(db_session, day.id, test_user.id, "Asha")
    _contact(db_session, day.id, test_user.id, "Bala")
    _contact(db_session, day.id, test_user.id, "Chitra", consent=False)
    segment_id = await _segment(client, auth_headers)

    res = await client.post(
        "/v1/api/campaigns", json=_campaign_body(segment_id), headers=auth_headers
    )

    assert res.status_code == 201, res.text
    counts = res.json()["counts"]
    assert counts["pending"] == 2 and counts["skipped"] == 1, counts
    assert send_quota.used(day.id) == 2, "the day was charged for the row it will skip"


async def test_a_run_gives_the_day_back_for_a_message_it_could_not_send(
    client: AsyncClient, auth_headers, db_session, day, approved_template, test_user, monkeypatch
):
    """
    One goes out and one is held by the per-contact limit: the day holds one.

    The release already existed; what did not was a reservation for it to give
    back, so this used to leave the workspace's day shorter than it really was.
    """
    import app.services.bulk_service as bulk_module

    queued = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", queued)
    first = _contact(db_session, day.id, test_user.id, "Asha")
    second = _contact(db_session, day.id, test_user.id, "Bala")
    segment_id = await _segment(client, auth_headers)
    created = await client.post(
        "/v1/api/campaigns", json=_campaign_body(segment_id), headers=auth_headers
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]
    assert send_quota.used(day.id) == 2, "the campaign did not reserve its two messages"

    sent = []
    monkeypatch.setattr(
        bulk_module.whatsapp_client,
        "send_template_sync",
        lambda **kwargs: sent.append(kwargs["to_number"]) or {"messages": [{"id": "wamid"}]},
    )
    monkeypatch.setattr(bulk_module, "_raise_credential_event", lambda *a, **k: None)
    monkeypatch.setattr(bulk_module.time, "sleep", lambda *_: None)

    from app.services import send_throttle

    def throttle(tenant_id, number):
        if number == second.phone:
            raise HTTPException(
                status_code=429,
                detail="This number has already had its 10 messages this minute.",
                headers={},
            )

    monkeypatch.setattr(send_throttle, "check", throttle)

    BulkService(db_session).run_job(job_id)

    db_session.expire_all()
    rows = db_session.query(BulkMessage).filter(BulkMessage.job_id == job_id).all()
    by_status = {}
    for row in rows:
        by_status.setdefault(row.status, []).append(row)
    assert len(by_status.get("sent", [])) == 1
    assert len(by_status.get("held", [])) == 1
    assert send_quota.used(day.id) == 1, (
        "the day still holds the message that was held instead of sent"
    )
    assert first.phone in sent


async def test_a_row_skipped_during_the_run_gives_its_part_of_the_day_back(
    client: AsyncClient, auth_headers, db_session, day, approved_template, test_user, monkeypatch
):
    """
    Consent withdrawn between building and sending.

    The row was reserved at creation like every other row that was going to be
    attempted, and the run skips it. Its part of the day has to come back, or a
    workspace loses part of its allowance to a message nobody was ever sent.
    """
    import app.services.bulk_service as bulk_module

    queued = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", queued)
    _contact(db_session, day.id, test_user.id, "Asha")
    leaves = _contact(db_session, day.id, test_user.id, "Bala")
    segment_id = await _segment(client, auth_headers)
    created = await client.post(
        "/v1/api/campaigns", json=_campaign_body(segment_id), headers=auth_headers
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]
    assert send_quota.used(day.id) == 2

    ConsentService(db_session).record(
        day.id, leaves.id, "whatsapp", "marketing", "revoked",
        basis="explicit", source="in_person", wording="Stop texting me",
    )

    monkeypatch.setattr(
        bulk_module.whatsapp_client,
        "send_template_sync",
        lambda **kwargs: {"messages": [{"id": "wamid"}]},
    )
    monkeypatch.setattr(bulk_module, "_raise_credential_event", lambda *a, **k: None)
    monkeypatch.setattr(bulk_module.time, "sleep", lambda *_: None)

    BulkService(db_session).run_job(job_id)

    db_session.expire_all()
    rows = db_session.query(BulkMessage).filter(BulkMessage.job_id == job_id).all()
    by_status = {}
    for row in rows:
        by_status.setdefault(row.status, []).append(row)
    assert len(by_status.get("sent", [])) == 1
    assert len(by_status.get("skipped", [])) == 1
    assert send_quota.used(day.id) == 1, (
        "the day still holds a message the run skipped for consent"
    )
