# tests/integration/test_campaigns.py
"""
Campaigns: who a send reaches, what it says, and what happens when somebody says no.

The three things that decide whether a campaign is trustworthy:

- the segment says who it is for, in words a person can read back;
- the personalisation either fills every variable or skips that person with a
  reason, because "Hi ," sent to a thousand people is worse than a skip;
- a template Meta has not approved cannot be used at all, and the unsubscribe
  link writes the same consent event the STOP keyword writes, so the next send
  skips the person who clicked it.

Meta and Resend are not reachable from here, so the client calls are replaced;
everything on this side of them runs for real.
"""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from httpx import AsyncClient

from app.models.bulk import BulkJob, BulkMessage
from app.models.crm import Contact
from app.models.whatsapp_template import WhatsAppTemplate
from app.services.consent_service import ConsentService
from app.services.personalisation import PersonalisationError, render, validate_tokens
from app.services.segments import SegmentError, validate_definition
from app.services.unsubscribe import UnsubscribeError, make_token, read_token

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


def _contact(db_session, tenant_id: int, owner_id: int, name: str, phone=None, email=None, consent=True):
    contact = Contact(
        tenant_id=tenant_id,
        name=name,
        phone=phone,
        email=email,
        owner_id=owner_id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    if consent:
        ConsentService(db_session).record(
            tenant_id, contact.id, "whatsapp", "marketing", "granted",
            basis="explicit", source="in_person", wording="Text me offers",
        )
        if email:
            ConsentService(db_session).record(
                tenant_id, contact.id, "email", "marketing", "granted",
                basis="explicit", source="in_person", wording="Email me offers",
            )
    return contact


# ---------------------------------------------------------------------------
# The segment vocabulary
# ---------------------------------------------------------------------------


def test_a_rule_the_product_cannot_carry_out_is_refused():
    with pytest.raises(SegmentError) as raised:
        validate_definition({"match": "all", "rules": [{"field": "astrology", "op": "is", "value": "leo"}]})

    assert "not a field a segment can use" in str(raised.value)


def test_a_segment_needs_a_rule():
    with pytest.raises(SegmentError):
        validate_definition({"match": "all", "rules": []})


async def test_a_segment_is_saved_with_a_readable_description(
    client: AsyncClient, auth_headers, workspace
):
    res = await client.post(
        "/v1/api/segments",
        json={
            "name": "Regulars in Chennai",
            "definition": {
                "match": "all",
                "rules": [{"field": "company", "op": "contains", "value": "Chennai"}],
            },
        },
        headers=auth_headers,
    )

    assert res.status_code == 201, res.text
    assert res.json()["described"] == "Company contains 'Chennai'"


async def test_two_segments_cannot_share_a_name(client: AsyncClient, auth_headers, workspace):
    payload = {
        "name": "Regulars",
        "definition": {"match": "all", "rules": [{"field": "email", "op": "exists", "value": None}]},
    }
    assert (await client.post("/v1/api/segments", json=payload, headers=auth_headers)).status_code == 201

    second = await client.post("/v1/api/segments", json=payload, headers=auth_headers)

    assert second.status_code == 409


# ---------------------------------------------------------------------------
# Who it reaches
# ---------------------------------------------------------------------------


async def test_preview_separates_who_matches_from_who_may_be_messaged(
    client: AsyncClient, auth_headers, workspace, test_user, db_session, approved_template
):
    _contact(db_session, workspace.id, test_user.id, "Asha", phone="+919000000001")
    _contact(db_session, workspace.id, test_user.id, "Bala", phone="+919000000002", consent=False)
    _contact(db_session, workspace.id, test_user.id, "Chitra", phone=None, consent=True)

    res = await client.post(
        "/v1/api/segments/preview",
        json={
            "definition": {"match": "all", "rules": [{"field": "created_at", "op": "after", "value": "2000-01-01"}]},
            "channel": "whatsapp",
            "template_name": "order_ready",
            "personalisation": ["{first_name|there}", "A-1024"],
        },
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["matched"] == 3
    assert body["eligible"] == 1
    # The number a person checks in their head: matched = received + skipped.
    assert body["matched"] == body["eligible"] + len(body["skipped"])
    reasons = {s["name"]: s["reason"] for s in body["skipped"]}
    assert "no marketing consent" in reasons["Bala"]
    assert "no phone number" in reasons["Chitra"]
    assert body["sample"][0]["values"] == ["Asha", "A-1024"]
    assert body["sample"][0]["text"] == "Hi Asha, your order A-1024 is ready."


def test_a_token_with_a_fallback_fills_and_one_without_skips():
    contact = Contact(id=1, tenant_id=1, name="Asha", owner_id=1)

    filled = render(contact, ["{first_name|there}", "A-1024"])
    assert filled.ok and filled.values == ["Asha", "A-1024"]

    empty = render(contact, ["{company}"])
    assert not empty.ok
    assert empty.missing == "company"

    fallback = render(contact, ["{company|a local business}"])
    assert fallback.values == ["a local business"]


def test_a_token_naming_a_field_the_product_does_not_hold_is_refused():
    with pytest.raises(PersonalisationError):
        validate_tokens(["{date_of_birth}"])


# ---------------------------------------------------------------------------
# The template rule
# ---------------------------------------------------------------------------


async def test_a_campaign_cannot_use_a_template_meta_has_not_approved(
    client: AsyncClient, auth_headers, workspace, test_user, db_session
):
    db_session.add(
        WhatsAppTemplate(
            tenant_id=workspace.id,
            name="draft_offer",
            language="en_US",
            category="MARKETING",
            status="PENDING",
            components=[BODY],
            created_by=test_user.id,
        )
    )
    db_session.commit()
    _contact(db_session, workspace.id, test_user.id, "Asha", phone="+919000000001")
    segment = (
        await client.post(
            "/v1/api/segments",
            json={
                "name": "Everyone",
                "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
            },
            headers=auth_headers,
        )
    ).json()

    res = await client.post(
        "/v1/api/campaigns",
        json={
            "name": "March offer",
            "channel": "whatsapp",
            "segment_id": segment["id"],
            "template_name": "draft_offer",
            "personalisation": ["{first_name|there}", "A-1024"],
        },
        headers=auth_headers,
    )

    assert res.status_code == 400
    assert "PENDING" in res.json()["detail"]


async def test_a_campaign_cannot_name_a_template_that_does_not_exist(
    client: AsyncClient, auth_headers, workspace, test_user, db_session
):
    _contact(db_session, workspace.id, test_user.id, "Asha", phone="+919000000001")
    segment = (
        await client.post(
            "/v1/api/segments",
            json={
                "name": "Everyone",
                "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
            },
            headers=auth_headers,
        )
    ).json()

    res = await client.post(
        "/v1/api/campaigns",
        json={
            "name": "March offer",
            "channel": "whatsapp",
            "segment_id": segment["id"],
            "template_name": "no_such_template",
            "personalisation": [],
        },
        headers=auth_headers,
    )

    assert res.status_code == 400
    assert "not a template in this workspace" in res.json()["detail"]


# ---------------------------------------------------------------------------
# Building one
# ---------------------------------------------------------------------------


async def test_a_campaign_records_every_recipient_it_will_not_reach(
    client: AsyncClient, auth_headers, workspace, test_user, db_session, approved_template, monkeypatch
):
    queued = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", queued)

    _contact(db_session, workspace.id, test_user.id, "Asha", phone="+919000000001")
    _contact(db_session, workspace.id, test_user.id, "Bala", phone="+919000000002", consent=False)

    segment = (
        await client.post(
            "/v1/api/segments",
            json={
                "name": "Everyone",
                "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
            },
            headers=auth_headers,
        )
    ).json()

    res = await client.post(
        "/v1/api/campaigns",
        json={
            "name": "March offer",
            "channel": "whatsapp",
            "segment_id": segment["id"],
            "template_name": "order_ready",
            "personalisation": ["{first_name|there}", "A-1024"],
        },
        headers=auth_headers,
    )

    assert res.status_code == 201, res.text
    body = res.json()
    assert body["counts"] == {"pending": 1, "skipped": 1}
    assert body["segment"]["name"] == "Everyone"
    assert body["personalisation"] == ["{first_name|there}", "A-1024"]
    assert body["not_sent"][0]["reason"] == "no marketing consent on whatsapp"
    queued.assert_called_once()


async def test_a_campaign_scheduled_for_later_is_not_queued(
    client: AsyncClient, auth_headers, workspace, test_user, db_session, approved_template, monkeypatch
):
    queued = MagicMock()
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", queued)

    _contact(db_session, workspace.id, test_user.id, "Asha", phone="+919000000001")
    segment = (
        await client.post(
            "/v1/api/segments",
            json={
                "name": "Everyone",
                "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
            },
            headers=auth_headers,
        )
    ).json()

    later = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    res = await client.post(
        "/v1/api/campaigns",
        json={
            "name": "Later",
            "channel": "whatsapp",
            "segment_id": segment["id"],
            "template_name": "order_ready",
            "personalisation": [],
            "scheduled_at": later,
        },
        headers=auth_headers,
    )

    assert res.status_code == 201, res.text
    assert res.json()["status"] == "scheduled"
    queued.assert_not_called()


async def test_a_campaign_is_not_visible_to_another_workspace(
    client: AsyncClient, auth_headers, workspace, test_user, db_session, approved_template,
    make_workspace_user, headers_for, monkeypatch,
):
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", MagicMock())
    _contact(db_session, workspace.id, test_user.id, "Asha", phone="+919000000001")
    segment = (
        await client.post(
            "/v1/api/segments",
            json={
                "name": "Everyone",
                "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
            },
            headers=auth_headers,
        )
    ).json()
    campaign = (
        await client.post(
            "/v1/api/campaigns",
            json={
                "name": "Mine",
                "channel": "whatsapp",
                "segment_id": segment["id"],
                "template_name": "order_ready",
                "personalisation": [],
            },
            headers=auth_headers,
        )
    ).json()

    stranger = make_workspace_user(role="admin")
    res = await client.get(f"/v1/api/campaigns/{campaign['id']}", headers=headers_for(stranger))

    assert res.status_code == 404


# ---------------------------------------------------------------------------
# The unsubscribe link
# ---------------------------------------------------------------------------


def test_a_token_names_one_contact_and_cannot_be_edited():
    token = make_token(tenant_id=7, contact_id=11, channel="email")
    assert read_token(token) == (7, 11, "email")

    tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
    with pytest.raises(UnsubscribeError):
        read_token(tampered)


async def test_clicking_unsubscribe_records_a_revocation_and_stops_the_next_send(
    client: AsyncClient, auth_headers, workspace, test_user, db_session, approved_template, monkeypatch
):
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", MagicMock())
    contact = _contact(db_session, workspace.id, test_user.id, "Asha", phone="+919000000001")
    token = make_token(workspace.id, contact.id, "whatsapp")

    page = await client.get(f"/v1/api/unsubscribe/{token}")

    # Opening the link changes nothing: a mail scanner that prefetches it must
    # not unsubscribe somebody who never clicked.
    assert page.status_code == 200
    assert "stop these messages" in page.text.lower()
    assert ConsentService(db_session).allows(workspace.id, contact.id, "whatsapp", "marketing")

    pressed = await client.post(
        f"/v1/api/unsubscribe/{token}",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert pressed.status_code == 200
    assert "unsubscribed" in pressed.text.lower()
    assert not ConsentService(db_session).allows(workspace.id, contact.id, "whatsapp", "marketing")

    # A second click is not an error.
    again = await client.post(f"/v1/api/unsubscribe/{token}")
    assert again.status_code == 200
    assert again.json()["already"] is True

    segment = (
        await client.post(
            "/v1/api/segments",
            json={
                "name": "Everyone",
                "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
            },
            headers=auth_headers,
        )
    ).json()
    preview = await client.post(
        "/v1/api/segments/preview",
        json={"segment_id": segment["id"], "channel": "whatsapp", "template_name": "order_ready"},
        headers=auth_headers,
    )

    assert preview.json()["eligible"] == 0
    assert "no marketing consent" in preview.json()["skipped"][0]["reason"]


async def test_a_forged_unsubscribe_link_says_so_without_revealing_anything(
    client: AsyncClient, workspace
):
    res = await client.get("/v1/api/unsubscribe/not-a-real-token")

    assert res.status_code == 404
    assert "not valid" in res.text.lower()


async def test_a_campaign_saved_when_the_queue_is_down_says_so(
    client: AsyncClient, auth_headers, workspace, test_user, db_session, monkeypatch
):
    """
    A queue that cannot be reached must not read as a server fault.

    The campaign row is committed before the queue is asked, so a 500 here left
    a campaign in the list that the person had been told had failed. The answer
    is a 503 that names the campaign and says nothing was sent.
    """
    db_session.add(
        WhatsAppTemplate(
            tenant_id=workspace.id,
            name="queue_down_offer",
            language="en_US",
            category="MARKETING",
            status="APPROVED",
            components=[BODY],
            created_by=test_user.id,
        )
    )
    db_session.commit()
    _contact(db_session, workspace.id, test_user.id, "Asha", phone="+919000000002")
    segment = (
        await client.post(
            "/v1/api/segments",
            json={
                "name": "Everyone with a phone",
                "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
            },
            headers=auth_headers,
        )
    ).json()

    def refuse(_job_id):
        raise RuntimeError("Retry limit exceeded while trying to reconnect")

    monkeypatch.setattr(
        "app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", refuse
    )

    res = await client.post(
        "/v1/api/campaigns",
        json={
            "name": "March offer",
            "channel": "whatsapp",
            "segment_id": segment["id"],
            "template_name": "queue_down_offer",
            "personalisation": ["{name|there}", "A-1024"],
        },
        headers=auth_headers,
    )

    assert res.status_code == 503
    detail = res.json()["detail"]
    assert detail["code"] == "queue_unavailable"
    job = db_session.query(BulkJob).filter(BulkJob.id == detail["campaign_id"]).one()
    assert job.status == "failed"


async def test_the_preview_numbers_add_up(
    client: AsyncClient, auth_headers, workspace, test_user, db_session, approved_template
):
    """
    "4 matched, 0 will receive it, 4 skipped" - and 4 = 0 + 4.

    Matched used to be counted after consent had dropped people, so the screen
    said "0 matched" above a list of four names. Whatever the rule does, the
    three numbers have to agree.
    """
    _contact(db_session, workspace.id, test_user.id, "Asha", phone="+919000000003", consent=True)
    _contact(db_session, workspace.id, test_user.id, "Bala", phone="+919000000004", consent=False)

    res = await client.post(
        "/v1/api/segments/preview",
        json={
            "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
            "channel": "whatsapp",
            "template_name": "order_ready",
            "personalisation": ["{first_name|there}", "A-1024"],
        },
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["matched"] == 2
    assert body["eligible"] == 1
    assert [s["name"] for s in body["skipped"]] == ["Bala"]
    assert body["matched"] == body["eligible"] + len(body["skipped"])


def test_a_segment_cannot_ask_about_consent():
    """
    Consent is a fact about permission, not about who a record is.

    Allowing it as a rule put the same question in two places - the segment and
    the gate every send runs - which is how the two drift apart.
    """
    with pytest.raises(SegmentError):
        validate_definition(
            {"match": "all", "rules": [{"field": "consent_marketing", "op": "is", "value": True}]}
        )


async def test_a_fallback_fills_a_variable_so_the_campaign_can_be_sent(
    client: AsyncClient, auth_headers, workspace, test_user, db_session, approved_template
):
    """
    A variable with a fallback counts as filled. If it did not, a template whose
    every variable carries a fallback could never be previewed or sent at all.
    """
    db_session.add(
        Contact(
            tenant_id=workspace.id, name="", email="nameless@example.com",
            phone="+919000000009", owner_id=test_user.id,
        )
    )
    db_session.commit()
    contact = (
        db_session.query(Contact)
        .filter(Contact.tenant_id == workspace.id, Contact.email == "nameless@example.com")
        .one()
    )
    ConsentService(db_session).record(
        workspace.id, contact.id, "whatsapp", "marketing", "granted",
        basis="explicit", source="in_person", wording="Message me offers",
    )

    res = await client.post(
        "/v1/api/segments/preview",
        json={
            "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
            "channel": "whatsapp",
            "template_name": "order_ready",
            "personalisation": ["{name|there}", "A-1024"],
        },
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["eligible"] == 1
    assert body["skipped"] == []
    assert body["sample"][0]["text"] == "Hi there, your order A-1024 is ready."


async def test_the_report_says_what_each_person_got_and_why_the_others_did_not(
    client: AsyncClient, auth_headers, workspace, test_user, db_session, approved_template, monkeypatch
):
    """
    The report reads back from the send, not from the plan.

    One person agreed to marketing and one did not. After the worker runs, the
    campaign must show a delivered row carrying the words that went out, a
    skipped row naming the person and the reason, and counts whose sum is the
    number of rows - the arithmetic a person checks by eye.
    """
    from app.models.bulk import BulkMessage
    from app.services.email_service import Emailer

    _contact(
        db_session, workspace.id, test_user.id, "Asha",
        email="asha@example.com", consent=True,
    )
    _contact(
        db_session, workspace.id, test_user.id, "Bala",
        email="bala@example.com", consent=False,
    )

    sent = []

    def fake_send(self, **kwargs):
        sent.append(kwargs)
        return {"id": "stub"}

    monkeypatch.setattr(Emailer, "send_mail", fake_send)
    monkeypatch.setattr("app.tasks.email_tasks.worker_session", lambda: db_session)
    # The queue is not part of this test; the worker is called directly below.
    monkeypatch.setattr("app.tasks.email_tasks.process_bulk_email_job.delay", MagicMock())

    segment = (
        await client.post(
            "/v1/api/segments",
            json={
                "name": "Everyone with an email",
                "definition": {"match": "all", "rules": [{"field": "email", "op": "exists", "value": None}]},
            },
            headers=auth_headers,
        )
    ).json()

    created = await client.post(
        "/v1/api/campaigns",
        json={
            "name": "Diwali note",
            "channel": "email",
            "segment_id": segment["id"],
            "template_name": "order_ready",
            "email_subject": "A note for you",
            "email_body": "Hi {name|there}, this is our Diwali note.",
            "personalisation": ["{name|there}"],
        },
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    campaign_id = created.json()["id"]

    from app.tasks.email_tasks import process_bulk_email_job

    process_bulk_email_job(campaign_id)

    report = (await client.get(f"/v1/api/campaigns/{campaign_id}", headers=auth_headers)).json()

    assert report["counts"].get("sent") == 1
    assert report["counts"].get("skipped") == 1
    assert report["recipients"] == sum(report["counts"].values())

    delivered = report["delivered"][0]
    assert delivered["name"] == "Asha"
    assert "Hi Asha, this is our Diwali note." in (delivered["rendered"] or "")
    assert "unsubscribe" in (delivered["rendered"] or "").lower()

    missed = report["not_sent"][0]
    assert missed["name"] == "Bala"
    assert "no marketing consent" in missed["reason"]
    # The row was already skipped when the campaign was built, so the reason is
    # the one the gate gave then, and the report repeats it rather than guessing.
    assert report["reasons"] == [{"reason": "no marketing consent on email", "count": 1}]

    # The row remembers who it was for, so the report survives a rename.
    rows = (
        db_session.query(BulkMessage)
        .filter(BulkMessage.job_id == campaign_id)
        .all()
    )
    assert all(row.contact_id for row in rows)


async def test_a_campaign_sends_the_language_that_was_chosen(
    client: AsyncClient, auth_headers, workspace, test_user, db_session, approved_template, monkeypatch
):
    """
    A template is a name and a language. Choosing the Hindi row must send Hindi,
    and a language the workspace has not had approved must be refused rather
    than quietly sent in the default one.
    """
    monkeypatch.setattr("app.tasks.whatsapp_tasks.process_bulk_whatsapp_job.delay", MagicMock())
    db_session.add(
        WhatsAppTemplate(
            tenant_id=workspace.id,
            name="order_ready",
            language="hi",
            category="UTILITY",
            status="APPROVED",
            components=[BODY],
            created_by=test_user.id,
        )
    )
    db_session.commit()
    _contact(db_session, workspace.id, test_user.id, "Asha", phone="+919000000001")

    segment = (
        await client.post(
            "/v1/api/segments",
            json={
                "name": "Everyone with a phone",
                "definition": {"match": "all", "rules": [{"field": "phone", "op": "exists", "value": None}]},
            },
            headers=auth_headers,
        )
    ).json()

    hindi = await client.post(
        "/v1/api/campaigns",
        json={
            "name": "Diwali in Hindi",
            "channel": "whatsapp",
            "segment_id": segment["id"],
            "template_name": "order_ready",
            "language_code": "hi",
            "personalisation": ["{name|there}", "A-1024"],
        },
        headers=auth_headers,
    )
    assert hindi.status_code == 201, hindi.text
    assert hindi.json()["language_code"] == "hi"

    # The list has to carry it too: a row that says only the template name
    # cannot tell a Hindi send from an English one.
    listed = (await client.get("/v1/api/campaigns", headers=auth_headers)).json()
    row = [c for c in listed if c["id"] == hindi.json()["id"]][0]
    assert row["language_code"] == "hi"

    unknown = await client.post(
        "/v1/api/campaigns",
        json={
            "name": "Diwali in French",
            "channel": "whatsapp",
            "segment_id": segment["id"],
            "template_name": "order_ready",
            "language_code": "fr",
            "personalisation": ["{name|there}", "A-1024"],
        },
        headers=auth_headers,
    )
    assert unknown.status_code == 400
    # The name exists, just not in French: the message has to say that rather
    # than sending the person looking for a typo.
    assert "no fr version" in unknown.text
    assert "en_US" in unknown.text and "hi" in unknown.text
