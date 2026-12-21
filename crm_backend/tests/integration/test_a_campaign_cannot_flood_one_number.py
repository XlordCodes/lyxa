# tests/integration/test_a_campaign_cannot_flood_one_number.py
"""
One campaign, one phone, and the limit that was never asked.

The red team proved it with the real sender against a stub: one contact, a
campaign listing the same number twenty times, one run, twenty template sends to
that number, all twenty rows marked sent. WHATSAPP_PER_CONTACT_PER_MINUTE is 10,
send_throttle.py exists, and the single-send route and the invoice path call it -
the campaign loop never did.

Two halves, and both are checked here rather than assumed:

- the loop asks the throttle before every send, and a refusal waits the window
  out once and then holds the row with the reason, so a message that did not go
  out is in the report instead of silently missing;
- a list that names one person twenty times is one message, because twenty
  identical sends from one number in a minute is the pattern Meta's spam signals
  are built to catch - the thing the workspace's own number gets restricted for.
"""

import uuid

import pytest

from app.models.bulk import BulkJob, BulkMessage
from app.models.crm import Contact
from app.services.bulk_service import BulkService
from app.services.consent_service import ConsentService

THE_NUMBER = "+919700000001"


class FakeRedis:
    """Just the counter commands the throttle uses."""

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


def _a_workspace_that_can_send(db_session, me):
    from app.models.tenant import Tenant

    workspace = db_session.get(Tenant, me.tenant_id)
    workspace.wa_access_token = "test-token"
    workspace.wa_phone_number_id = f"PNID{uuid.uuid4().hex[:10]}"
    db_session.commit()


def _a_customer_who_said_yes(db_session, me, number=THE_NUMBER):
    contact = Contact(
        tenant_id=me.tenant_id, owner_id=me.id, name="Person", phone=number
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    ConsentService(db_session).record(
        me.tenant_id, contact.id, "whatsapp", "marketing", "granted",
        basis="explicit", source="in_person", wording="Yes, send me offers.",
        actor_id=me.id,
    )
    return contact


def test_a_campaign_cannot_put_twenty_messages_on_one_phone(
    db_session, make_workspace_user, counter, monkeypatch
):
    """
    Twenty rows for one number, a limit of ten a minute: ten go, ten are held.

    Before the fix all twenty were sent and all twenty rows said "sent", which is
    the reproduction the red team handed over.
    """
    me = make_workspace_user()
    _a_workspace_that_can_send(db_session, me)
    _a_customer_who_said_yes(db_session, me)

    job = BulkJob(tenant_id=me.tenant_id, template_name="offer", language_code="en_US")
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)
    db_session.add_all([
        BulkMessage(job_id=job.id, tenant_id=job.tenant_id, to_number=THE_NUMBER, status="pending")
        for _ in range(20)
    ])
    db_session.commit()

    import app.services.bulk_service as bulk_module

    sent = []
    monkeypatch.setattr(
        bulk_module.whatsapp_client,
        "send_template_sync",
        lambda **kwargs: sent.append(kwargs["to_number"]) or {"messages": [{"id": "wamid"}]},
    )
    monkeypatch.setattr(bulk_module, "_raise_credential_event", lambda *a, **k: None)
    # The wait is the fix working, not the thing under test: a real sleep would
    # put a minute of wall clock in the gate for every row that is held.
    monkeypatch.setattr(bulk_module.time, "sleep", lambda *_: None)

    finished = BulkService(db_session).run_job(job.id)

    assert len(sent) == 10, (
        f"one number received {len(sent)} messages in one run; the per-contact "
        "limit is 10 a minute and the campaign loop must ask it"
    )
    rows = (
        db_session.query(BulkMessage)
        .filter(BulkMessage.job_id == job.id)
        .all()
    )
    held = [row for row in rows if row.status == "held"]
    assert len(held) == 10, (
        f"{len(held)} rows were held; the other ten must not be marked sent, "
        "failed or left pending"
    )
    assert all(row.last_error and "10 messages" in row.last_error for row in held), (
        f"a held row must say why it was held, not just that it was: "
        f"{[row.last_error for row in held]}"
    )
    assert finished.status == "partial", (
        f"the campaign reported {finished.status!r} with ten messages held"
    )


def test_a_list_that_names_one_person_twenty_times_is_one_message(
    db_session, make_workspace_user, counter
):
    """
    The same phone written five ways is one person, and one message.

    The spellings are what somebody's pasted list actually looks like - with and
    without the 91, with spaces - so this is the case a real import produces.
    """
    me = make_workspace_user()
    _a_workspace_that_can_send(db_session, me)

    spellings = [
        "+919700000001",
        "919700000001",
        "+91 97000 00001",
        "+91-97000-00001",
        "097000 00001",
    ]
    job = BulkService(db_session).create_job(
        tenant_id=me.tenant_id,
        channel="whatsapp",
        template_name="offer",
        language_code="en_US",
        components=[],
        numbers=spellings * 4 + ["+919700000002"],
        emails=[],
    )

    rows = (
        db_session.query(BulkMessage)
        .filter(BulkMessage.job_id == job.id)
        .order_by(BulkMessage.id)
        .all()
    )
    assert len(rows) == 2, (
        f"{len(rows)} messages queued for two people: {[row.to_number for row in rows]}"
    )
    assert rows[0].to_number == "+919700000001", (
        "the first spelling is the one kept, so the report reads like the list did"
    )
    assert rows[1].to_number == "+919700000002"
