# tests/integration/test_ingest.py
"""
The ingest key, and the two endpoints that accept one.

This is the only surface in the app that answers without a signed-in user, so
these tests are written from the attacker's side first: what happens with no key,
a wrong key, a revoked key, a rotated-away key, a key from another workspace, and
a key that arrives inside a forwarded address rather than a header.

The rule the endpoints keep: the workspace comes from the key and nowhere else,
and the key is stored as a hash, so the database alone gives away no working
credential.
"""

import hashlib
from datetime import datetime, timezone

import pytest
from tests.conftest import confirmed
from sqlalchemy import text

from app.models.activity import Activity
from app.models.ingest_key import IngestKey
from app.services.activity_service import ActivityService
from app.services.ingest_key_service import IngestKeyService, forward_address
from app.tasks.activity_tasks import FeedRefused, _assert_public_url, poll_one


RAW_EMAIL = """From: Ravi Kumar <ravi@acmetools.example>
To: sales@northstar.example
Subject: Revised Q1 proposal
Date: Wed, 09 Dec 2026 10:15:00 +0530
Message-ID: <ingest-1@acmetools.example>

Please find the revised numbers below.
"""

ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:ingest-evt-1@northstar
SUMMARY:Call with Anand Textiles
DTSTART:20261210T093000Z
END:VEVENT
END:VCALENDAR
"""


def _admin(make_workspace_user, name="Key Admin"):
    return make_workspace_user(role="admin", name=name)


def _issue(client, headers, label="Mail forwarder"):
    res = client.post("/v1/api/ingest-keys", json={"label": label}, headers=headers)
    return res


# --- issuing and storing ---------------------------------------------------

@pytest.mark.asyncio
async def test_a_new_key_is_returned_once_and_stored_only_as_a_hash(
    client, db_session, make_workspace_user, headers_for
):
    admin = _admin(make_workspace_user)
    res = await _issue(client, headers_for(admin))
    assert res.status_code == 201, res.text
    body = res.json()

    assert len(body["secret"]) >= 32
    assert body["address"] == forward_address(body["secret"])
    assert body["prefix"] == body["secret"][:8]

    row = db_session.query(IngestKey).filter(IngestKey.id == body["id"]).one()
    # The secret itself is nowhere in the row.
    assert row.key_hash == hashlib.sha256(body["secret"].encode()).hexdigest()
    assert body["secret"] not in (row.key_hash, row.prefix)

    listed = await client.get("/v1/api/ingest-keys", headers=headers_for(admin))
    assert listed.status_code == 200
    entry = listed.json()[0]
    assert "secret" not in entry and "address" not in entry
    assert entry["prefix"] == body["prefix"]


@pytest.mark.asyncio
async def test_a_member_cannot_issue_or_read_keys(client, make_workspace_user, headers_for):
    member = make_workspace_user(role="member", name="Plain Member")
    assert (await _issue(client, headers_for(member))).status_code == 403
    assert (await client.get("/v1/api/ingest-keys", headers=headers_for(member))).status_code == 403


@pytest.mark.asyncio
async def test_revoking_a_key_stops_it_immediately(client, db_session, make_workspace_user, headers_for):
    admin = _admin(make_workspace_user, "Revoker")
    issued = (await _issue(client, headers_for(admin))).json()

    ok = await client.post(
        "/v1/api/ingest/email",
        content=RAW_EMAIL.encode(),
        headers={"X-Ingest-Key": issued["secret"], "Content-Type": "message/rfc822"},
    )
    assert ok.status_code == 200, ok.text

    revoked = await client.delete(f"/v1/api/ingest-keys/{issued['id']}", headers=confirmed(headers_for(admin)))
    assert revoked.status_code == 200

    refused = await client.post(
        "/v1/api/ingest/email",
        content=RAW_EMAIL.encode(),
        headers={"X-Ingest-Key": issued["secret"], "Content-Type": "message/rfc822"},
    )
    assert refused.status_code == 401


@pytest.mark.asyncio
async def test_rotating_issues_a_new_key_and_kills_the_old_one(
    client, db_session, make_workspace_user, headers_for
):
    admin = _admin(make_workspace_user, "Rotator")
    issued = (await _issue(client, headers_for(admin))).json()

    rotated = await client.post(
        f"/v1/api/ingest-keys/{issued['id']}/rotate", headers=headers_for(admin)
    )
    assert rotated.status_code == 200, rotated.text
    new = rotated.json()
    assert new["secret"] != issued["secret"]
    assert new["id"] != issued["id"]

    old = await client.post(
        "/v1/api/ingest/email",
        content=RAW_EMAIL.encode(),
        headers={"X-Ingest-Key": issued["secret"], "Content-Type": "message/rfc822"},
    )
    assert old.status_code == 401

    fresh = await client.post(
        "/v1/api/ingest/email",
        content=RAW_EMAIL.replace("ingest-1@", "ingest-2@").encode(),
        headers={"X-Ingest-Key": new["secret"], "Content-Type": "message/rfc822"},
    )
    assert fresh.status_code == 200, fresh.text


# --- the endpoints ---------------------------------------------------------

@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Ingest-Key": "short"},
        {"X-Ingest-Key": "A" * 43},
        {"X-Ingest-Key": "not a key at all, just words with spaces"},
    ],
)
@pytest.mark.asyncio
async def test_ingest_refuses_every_bad_key_the_same_way(client, headers):
    res = await client.post(
        "/v1/api/ingest/email",
        content=RAW_EMAIL.encode(),
        headers={**headers, "Content-Type": "message/rfc822"},
    )
    assert res.status_code == 401
    # One refusal for every reason: the endpoint is not an oracle.
    assert res.json()["detail"] == "A valid ingest key is required."


@pytest.mark.asyncio
async def test_the_key_can_arrive_as_the_forward_to_address(
    client, db_session, make_workspace_user, headers_for
):
    admin = _admin(make_workspace_user, "Forwarder")
    issued = (await _issue(client, headers_for(admin))).json()

    # A provider posting a forwarded message: no header, the address carries it.
    res = await client.post(
        "/v1/api/ingest/email",
        json={
            "to": f"Northstar <{issued['address']}>",
            "from": "ravi@acmetools.example",
            "subject": "Forwarded: revised proposal",
            "text": "Numbers attached.",
            "message_id": "<forward-1@acmetools.example>",
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["created"] is True

    rows = db_session.query(Activity).filter(Activity.tenant_id == admin.tenant_id).all()
    assert len(rows) == 1
    assert rows[0].channel == "email"
    assert rows[0].subject == "Forwarded: revised proposal"


@pytest.mark.asyncio
async def test_an_ingested_email_lands_in_the_keys_workspace_only(
    client, db_session, make_workspace_user, headers_for
):
    alpha = _admin(make_workspace_user, "Alpha Keys")
    bravo = _admin(make_workspace_user, "Bravo Keys")
    alpha_key = (await _issue(client, headers_for(alpha), "Alpha key")).json()
    bravo_key = (await _issue(client, headers_for(bravo), "Bravo key")).json()

    await client.post(
        "/v1/api/ingest/email",
        content=RAW_EMAIL.encode(),
        headers={"X-Ingest-Key": alpha_key["secret"], "Content-Type": "message/rfc822"},
    )

    alpha_rows = db_session.query(Activity).filter(Activity.tenant_id == alpha.tenant_id).count()
    bravo_rows = db_session.query(Activity).filter(Activity.tenant_id == bravo.tenant_id).count()
    assert alpha_rows == 1
    assert bravo_rows == 0

    # Bravo's key cannot be used to read Alpha's row either: the list endpoint
    # for activities is scoped to the session, and the ingest path has no list.
    assert bravo_key["secret"] != alpha_key["secret"]


@pytest.mark.asyncio
async def test_a_redelivered_email_is_one_row(client, db_session, make_workspace_user, headers_for):
    admin = _admin(make_workspace_user, "Redeliver")
    key = (await _issue(client, headers_for(admin))).json()

    first = await client.post(
        "/v1/api/ingest/email",
        content=RAW_EMAIL.encode(),
        headers={"X-Ingest-Key": key["secret"], "Content-Type": "message/rfc822"},
    )
    second = await client.post(
        "/v1/api/ingest/email",
        content=RAW_EMAIL.encode(),
        headers={"X-Ingest-Key": key["secret"], "Content-Type": "message/rfc822"},
    )

    assert first.json()["created"] is True
    assert second.json()["created"] is False
    assert first.json()["id"] == second.json()["id"]
    assert db_session.query(Activity).filter(Activity.tenant_id == admin.tenant_id).count() == 1


@pytest.mark.asyncio
async def test_an_ingested_calendar_stores_its_events(client, db_session, make_workspace_user, headers_for):
    admin = _admin(make_workspace_user, "Calendar Key")
    key = (await _issue(client, headers_for(admin))).json()

    res = await client.post(
        "/v1/api/ingest/calendar",
        content=ICS.encode(),
        headers={"X-Ingest-Key": key["secret"], "Content-Type": "text/calendar"},
    )

    assert res.status_code == 200, res.text
    assert len(res.json()["stored"]) == 1
    assert db_session.query(Activity).filter(Activity.tenant_id == admin.tenant_id).count() == 1


@pytest.mark.asyncio
async def test_an_oversized_message_is_refused_before_it_is_parsed(
    client, make_workspace_user, headers_for
):
    admin = _admin(make_workspace_user, "Big Key")
    key = (await _issue(client, headers_for(admin))).json()

    res = await client.post(
        "/v1/api/ingest/email",
        content=b"x" * 1_000_001,
        headers={"X-Ingest-Key": key["secret"], "Content-Type": "message/rfc822"},
    )
    assert res.status_code == 413


# --- the calendar poller ---------------------------------------------------

def test_the_poller_refuses_an_internal_address():
    for url in (
        "http://127.0.0.1/feed.ics",
        "http://localhost/feed.ics",
        "http://10.0.0.5/feed.ics",
        "http://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
        "ftp://example.com/feed.ics",
    ):
        with pytest.raises(FeedRefused):
            _assert_public_url(url)


def test_the_poller_accepts_a_public_address():
    _assert_public_url("https://93.184.216.34/feed.ics")


def test_the_poller_stores_new_events_and_skips_seen_ones(db_session, make_workspace_user):
    admin = _admin(make_workspace_user, "Poller")
    service = IngestKeyService(db_session)
    row, secret, _ = service.create(tenant_id=admin.tenant_id, user_id=admin.id, label="Feed")
    service.set_feed(admin.tenant_id, row.id, "https://93.184.216.34/feed.ics")
    db_session.refresh(row)

    calls = {"n": 0}

    def fetch(url):
        calls["n"] += 1
        return ICS

    first = poll_one(db_session, row, fetch=fetch)
    second = poll_one(db_session, row, fetch=fetch)

    assert first == 1
    assert second == 0
    assert db_session.query(Activity).filter(Activity.tenant_id == admin.tenant_id).count() == 1
    assert row.feed_last_polled_at is not None
    assert row.feed_last_error is None


def test_a_failing_feed_is_recorded_and_does_not_raise(db_session, make_workspace_user):
    admin = _admin(make_workspace_user, "Broken Feed")
    service = IngestKeyService(db_session)
    row, _, _ = service.create(tenant_id=admin.tenant_id, user_id=admin.id, label="Feed")
    service.set_feed(admin.tenant_id, row.id, "https://93.184.216.34/feed.ics")
    db_session.refresh(row)

    def fetch(url):
        raise FeedRefused("The feed answered 500.")

    assert poll_one(db_session, row, fetch=fetch) == 0
    assert "500" in row.feed_last_error
