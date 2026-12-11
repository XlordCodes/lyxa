# tests/integration/test_activities.py
"""
The capture layer, against real rows.

What has to hold: a conversation that arrives is stored once even when the
sender retries, it lands in the workspace that captured it and no other, it is
linked to the right customer when the sender is recognisable and kept when it is
not, and the assistant can then find it by text and by customer.

The parsers get the same treatment: a pasted email must keep its sender, its
subject and its date, and a calendar export must keep the event's own timezone.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.models.activity import Activity
from app.models.crm import Contact, Lead
from app.services.activity_parsers import parse_email, parse_ics
from app.services.activity_service import MAX_BODY_CHARS, ActivityError, ActivityService
from app.services.ai_tools import run_tool


def _workspace(db, make_workspace_user, label: str):
    user = make_workspace_user(name=label)
    contact = Contact(
        tenant_id=user.tenant_id,
        name=f"{label} Customer",
        email=f"{label.lower()}@buyer.example",
        phone=f"+91980000{abs(hash(label)) % 10000:04d}",
        owner_id=user.id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    lead = Lead(
        tenant_id=user.tenant_id,
        name=f"{label} Lead",
        email=f"{label.lower()}@buyer.example",
        status="new",
        owner_id=user.id,
        contact_id=contact.id,
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return user, contact, lead


# --- writing ---------------------------------------------------------------

def test_a_captured_note_is_stored_and_linked_by_sender(db_session, make_workspace_user):
    user, contact, _ = _workspace(db_session, make_workspace_user, "Alpha")
    service = ActivityService(db_session)

    row, created = service.capture(
        tenant_id=user.tenant_id,
        channel="note",
        body="Ravi asked for the revised proposal before Friday.",
        participants=[{"address": contact.email, "role": "from"}],
    )

    assert created is True
    assert row.id is not None
    assert row.tenant_id == user.tenant_id
    # Linked to the customer the sender belongs to, without the caller naming one.
    assert row.contact_id == contact.id


def test_the_same_delivery_twice_stores_one_row(db_session, make_workspace_user):
    user, _, _ = _workspace(db_session, make_workspace_user, "Bravo")
    service = ActivityService(db_session)

    first, created_first = service.capture(
        tenant_id=user.tenant_id,
        channel="email",
        body="Please send the invoice.",
        external_id="<msg-1@buyer.example>",
    )
    second, created_second = service.capture(
        tenant_id=user.tenant_id,
        channel="email",
        body="Please send the invoice.",
        external_id="<msg-1@buyer.example>",
    )

    assert created_first is True
    assert created_second is False
    assert first.id == second.id
    assert db_session.query(Activity).filter(Activity.tenant_id == user.tenant_id).count() == 1


def test_the_same_external_id_in_another_workspace_is_a_different_row(
    db_session, make_workspace_user
):
    alpha, _, _ = _workspace(db_session, make_workspace_user, "Charlie")
    bravo, _, _ = _workspace(db_session, make_workspace_user, "Delta")
    service = ActivityService(db_session)

    a, _ = service.capture(
        tenant_id=alpha.tenant_id, channel="email", body="Same id, different shop.", external_id="dup-1"
    )
    b, created = service.capture(
        tenant_id=bravo.tenant_id, channel="email", body="Same id, different shop.", external_id="dup-1"
    )

    assert created is True
    assert a.id != b.id


def test_a_contact_from_another_workspace_is_refused(db_session, make_workspace_user):
    alpha, alpha_contact, _ = _workspace(db_session, make_workspace_user, "Echo")
    bravo, _, _ = _workspace(db_session, make_workspace_user, "Foxtrot")
    service = ActivityService(db_session)

    with pytest.raises(ActivityError):
        service.capture(
            tenant_id=bravo.tenant_id,
            channel="note",
            body="Trying to attach to someone else's customer.",
            contact_id=alpha_contact.id,
        )
    assert db_session.query(Activity).filter(Activity.tenant_id == bravo.tenant_id).count() == 0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"channel": "carrier-pigeon", "body": "hello"},
        {"channel": "note", "body": "   "},
        {"channel": "note", "body": "x" * (MAX_BODY_CHARS + 1)},
        {"channel": "note", "body": "hello", "direction": "sideways"},
    ],
)
def test_capture_refuses_what_it_cannot_store(db_session, make_workspace_user, kwargs):
    user, _, _ = _workspace(db_session, make_workspace_user, "Golf")
    service = ActivityService(db_session)
    with pytest.raises(ActivityError):
        service.capture(tenant_id=user.tenant_id, **kwargs)


def test_capture_refuses_without_a_workspace(db_session):
    with pytest.raises(ActivityError):
        ActivityService(db_session).capture(tenant_id=0, channel="note", body="no tenant")


# --- reading ---------------------------------------------------------------

def test_search_finds_the_text_and_stays_inside_the_workspace(db_session, make_workspace_user):
    alpha, _, _ = _workspace(db_session, make_workspace_user, "Hotel")
    bravo, _, _ = _workspace(db_session, make_workspace_user, "India")
    service = ActivityService(db_session)

    service.capture(tenant_id=alpha.tenant_id, channel="email", body="We need the invoice corrected.")
    service.capture(tenant_id=bravo.tenant_id, channel="email", body="We need the invoice corrected too.")

    alpha_hits = service.search(alpha.tenant_id, "invoice corrected")
    bravo_hits = service.search(bravo.tenant_id, "invoice corrected")

    assert len(alpha_hits) == 1
    assert len(bravo_hits) == 1
    assert alpha_hits[0].id != bravo_hits[0].id


def test_search_says_nothing_for_an_empty_term(db_session, make_workspace_user):
    user, _, _ = _workspace(db_session, make_workspace_user, "Juliet")
    assert ActivityService(db_session).search(user.tenant_id, "   ") == []


def test_search_messages_reaches_captured_email(db_session, make_workspace_user):
    """The assistant's own function, not just the service."""
    user, contact, _ = _workspace(db_session, make_workspace_user, "Kilo")
    ActivityService(db_session).capture(
        tenant_id=user.tenant_id,
        channel="email",
        body="Could you confirm the delivery window for the January order?",
        subject="January order",
        participants=[{"address": contact.email, "role": "from"}],
    )

    result = run_tool("search_messages", db_session, user.tenant_id, {"query": "delivery window"})

    assert result.row_count == 1
    assert result.rows[0][1] == "Email"
    # The sender is the customer, so the row says their name: an address in a
    # column is a number the reader has to translate.
    assert result.rows[0][2] == contact.name
    assert result.label == "what was said"


def test_contact_timeline_includes_a_captured_transcript(db_session, make_workspace_user):
    user, contact, _ = _workspace(db_session, make_workspace_user, "Lima")
    ActivityService(db_session).capture(
        tenant_id=user.tenant_id,
        channel="transcript",
        body="They asked whether we can hold the price until March.",
        contact_id=contact.id,
        occurred_at=datetime.now(timezone.utc) - timedelta(hours=2),
    )

    result = run_tool("contact_timeline", db_session, user.tenant_id, {"contact_id": contact.id})

    kinds = [row[1] for row in result.rows]
    assert "Transcript" in kinds


def test_search_caps_how_many_rows_it_returns(db_session, make_workspace_user):
    """The cap is real: thirty matching rows come back as twenty-five."""
    user, _, _ = _workspace(db_session, make_workspace_user, "Quebec")
    service = ActivityService(db_session)
    for index in range(30):
        service.capture(
            tenant_id=user.tenant_id,
            channel="note",
            body=f"Note {index} about the pending order.",
            external_id=f"cap-{index}",
        )

    hits = service.search(user.tenant_id, "pending order")

    assert len(hits) == 25


def test_search_can_be_narrowed_to_one_customer(db_session, make_workspace_user):
    user, contact, _ = _workspace(db_session, make_workspace_user, "Romeo")
    other = Contact(tenant_id=user.tenant_id, name="Someone Else", owner_id=user.id)
    db_session.add(other)
    db_session.commit()
    db_session.refresh(other)

    service = ActivityService(db_session)
    service.capture(tenant_id=user.tenant_id, channel="note", body="Mentioned the deposit.", contact_id=contact.id)
    service.capture(tenant_id=user.tenant_id, channel="note", body="Mentioned the deposit too.", contact_id=other.id)

    hits = service.search(user.tenant_id, "deposit", contact_id=contact.id)

    assert [hit.contact_id for hit in hits] == [contact.id]


# --- the policy, not just the check in the service -------------------------

@pytest.fixture
def rls_role(db_session):
    """Run the queries as a role that cannot step past the policies."""
    from app.core.rls import apply_tenant_rls
    from app.database import Base

    apply_tenant_rls(db_session.connection(), Base.metadata)
    db_session.execute(text("CREATE ROLE rls_test_role NOLOGIN"))
    db_session.execute(text("GRANT USAGE ON SCHEMA public TO rls_test_role"))
    db_session.execute(
        text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO rls_test_role")
    )
    db_session.execute(text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO rls_test_role"))
    db_session.execute(text("SET ROLE rls_test_role"))
    yield
    try:
        db_session.rollback()
    except Exception:
        pass
    try:
        db_session.execute(text("RESET ROLE"))
    except Exception:
        pass


@pytest.fixture
def two_workspaces_with_notes(db_session, make_workspace_user):
    """Two workspaces, one note each, written before the session loses its rights."""
    alpha, _, _ = _workspace(db_session, make_workspace_user, "Tango")
    bravo, _, _ = _workspace(db_session, make_workspace_user, "Uniform")
    service = ActivityService(db_session)
    service.capture(tenant_id=alpha.tenant_id, channel="note", body="Alpha only.")
    service.capture(tenant_id=bravo.tenant_id, channel="note", body="Bravo only.")
    # Plain ids: once the session acts as the restricted role it cannot read
    # the users table, and touching an ORM object would fail on the policy
    # rather than on the thing under test.
    return alpha.tenant_id, bravo.tenant_id


def test_the_policy_hides_activities_from_another_workspace(
    db_session, two_workspaces_with_notes, rls_role
):
    """
    The service filters by tenant, and the policy is the second line: a query
    that forgot the filter still cannot read across a workspace boundary.
    """
    _, bravo_tenant = two_workspaces_with_notes

    db_session.execute(
        text("SELECT set_config('app.current_tenant', :tenant, true)"),
        {"tenant": str(bravo_tenant)},
    )

    # No tenant filter in this query at all: the policy is what stops it.
    visible = db_session.execute(text("SELECT body FROM activities")).fetchall()

    assert [row[0] for row in visible] == ["Bravo only."]


# --- parsers ---------------------------------------------------------------

def test_a_pasted_email_keeps_sender_subject_and_date():
    raw = (
        "From: Ravi Kumar <Ravi@AcmeTools.example>\n"
        "To: sales@northstar.example\n"
        "Subject: Revised Q1 proposal\n"
        "Date: Wed, 09 Dec 2026 10:15:00 +0530\n"
        "Message-ID: <abc123@acmetools.example>\n"
        "\n"
        "Please find the revised numbers below.\n"
    )

    parsed = parse_email(raw)

    assert parsed["channel"] == "email"
    assert parsed["subject"] == "Revised Q1 proposal"
    assert parsed["occurred_at"].year == 2026
    assert parsed["occurred_at"].month == 12
    assert parsed["occurred_at"].day == 9
    # The address, not the display name, because that is what a contact stores.
    assert {"address": "ravi@acmetools.example", "role": "from"} in parsed["participants"]
    assert "revised numbers" in parsed["body"]
    assert parsed["external_id"] == "<abc123@acmetools.example>"


def test_a_pasted_calendar_export_keeps_each_events_own_timezone():
    ics = (
        "BEGIN:VCALENDAR\n"
        "BEGIN:VEVENT\n"
        "UID:evt-1@northstar\n"
        "SUMMARY:Call with Anand Textiles\n"
        "DTSTART:20261210T093000Z\n"
        "ORGANIZER:mailto:Anand@AnandTex.example\n"
        "END:VEVENT\n"
        "BEGIN:VEVENT\n"
        "UID:evt-2@northstar\n"
        "SUMMARY:Internal pipeline review\n"
        "DTSTART;TZID=Asia/Kolkata:20261211T160000\n"
        "END:VEVENT\n"
        "END:VCALENDAR\n"
    )

    events = parse_ics(ics)

    assert len(events) == 2
    assert events[0]["occurred_at"].hour == 9
    assert events[0]["occurred_at"].utcoffset() == timedelta(0)
    # 16:00 in Kolkata is 16:00 there, not 16:00 UTC.
    assert events[1]["occurred_at"].utcoffset() == timedelta(hours=5, minutes=30)
    assert {"address": "anand@anandtex.example", "role": "organizer"} in events[0]["participants"]


def test_a_paste_that_is_not_a_calendar_is_refused():
    with pytest.raises(ValueError):
        parse_ics("just some words")


def test_an_empty_email_paste_is_refused():
    with pytest.raises(ValueError):
        parse_email("   ")


# --- the routes ------------------------------------------------------------

@pytest.mark.asyncio
async def test_paste_an_email_through_the_route(client, db_session, make_workspace_user, headers_for):
    user, contact, _ = _workspace(db_session, make_workspace_user, "Mike")
    raw = (
        f"From: {contact.email}\n"
        "Subject: Invoice correction\n"
        "Date: Thu, 10 Dec 2026 12:00:00 +0530\n"
        "Message-ID: <route-1@buyer.example>\n"
        "\n"
        "The invoice total is wrong by 2,000.\n"
    )

    res = await client.post(
        "/v1/api/activities/paste",
        json={"kind": "email", "text": raw},
        headers=headers_for(user),
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body) == 1
    assert body[0]["channel"] == "email"
    assert body[0]["subject"] == "Invoice correction"
    assert body[0]["contact_id"] == contact.id

    # The same paste again is a no-op, not a second copy.
    again = await client.post(
        "/v1/api/activities/paste",
        json={"kind": "email", "text": raw},
        headers=headers_for(user),
    )
    assert again.json()[0]["id"] == body[0]["id"]
    assert again.json()[0]["created"] is False


@pytest.mark.asyncio
async def test_a_viewer_cannot_capture(client, db_session, make_workspace_user, headers_for):
    """Reading is a viewer's right; writing an activity is not."""
    viewer = make_workspace_user(role="viewer", name="Victor Viewer")
    before = db_session.query(Activity).count()

    res = await client.post(
        "/v1/api/activities",
        json={"channel": "note", "body": "A viewer trying to write."},
        headers=headers_for(viewer),
    )

    assert res.status_code == 403
    assert db_session.query(Activity).count() == before


@pytest.mark.asyncio
async def test_the_list_route_refuses_a_limit_above_the_cap(client, make_workspace_user, headers_for):
    user = make_workspace_user(name="Sierra")
    res = await client.get("/v1/api/activities?contact_id=1&limit=500", headers=headers_for(user))
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_the_route_refuses_an_unknown_kind(client, make_workspace_user, headers_for):
    user = make_workspace_user(name="November")
    res = await client.post(
        "/v1/api/activities/paste",
        json={"kind": "hologram", "text": "hello"},
        headers=headers_for(user),
    )
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_the_route_needs_a_signed_in_member(client, db_session):
    before = db_session.query(Activity).count()
    res = await client.post("/v1/api/activities", json={"channel": "note", "body": "anonymous"})
    assert res.status_code in (401, 403)
    # Refused, not refused-after-writing: the row count is the check.
    assert db_session.query(Activity).count() == before


@pytest.mark.asyncio
async def test_a_captured_activity_is_invisible_to_another_workspace_route(
    client, db_session, make_workspace_user, headers_for
):
    alpha, _, _ = _workspace(db_session, make_workspace_user, "Oscar")
    bravo, _, _ = _workspace(db_session, make_workspace_user, "Papa")

    await client.post(
        "/v1/api/activities",
        json={"channel": "note", "body": "Alpha's private note about pricing."},
        headers=headers_for(alpha),
    )

    res = await client.get("/v1/api/activities", headers=headers_for(bravo))
    assert res.status_code == 200
    assert res.json() == []
