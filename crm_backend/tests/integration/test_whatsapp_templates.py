# tests/integration/test_whatsapp_templates.py
"""
WhatsApp templates: what the workspace wrote, what Meta said, and what that
stops it from sending.

Meta's rules are the subject here, so the tests are written the way Meta states
them: a name is lower case, digits and underscores; a body's variables run from
{{1}} with no gaps and carry example values; a template that has not been
approved cannot be sent; and a free-form message outside the 24-hour service
window cannot be sent at all.

Meta itself is replaced by a stub, so every assertion is about what this side
does with the answer.
"""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from app.integrations.whatsapp_client import WhatsAppAPIError
from app.models.crm import Contact
from app.models.whatsapp_template import WhatsAppTemplate
from app.services.chat_service import ChatService
from app.services.consent_service import ConsentService

pytestmark = pytest.mark.asyncio


BODY = {
    "type": "BODY",
    "text": "Hi {{1}}, your order {{2}} is on its way.",
    "example": {"body_text": [["Asha", "A-1024"]]},
}


@pytest.fixture
def whatsapp_workspace(test_workspace, db_session):
    """The test workspace, configured the way a real one is."""
    tenant, _roles = test_workspace
    tenant.wa_phone_number_id = "109900000000001"
    tenant.wa_access_token = "EAAG_test_token"
    tenant.wa_business_account_id = "109900000000002"
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    return tenant


@pytest.fixture
def consented_customer(db_session, whatsapp_workspace, test_user):
    contact = Contact(
        tenant_id=whatsapp_workspace.id,
        name="Asha",
        phone="+919000000001",
        owner_id=test_user.id,
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    ConsentService(db_session).record(
        whatsapp_workspace.id, contact.id, "whatsapp", "service", "granted",
        basis="implied_transaction",
    )
    return contact


async def _draft(client, headers, name="order_dispatched", components=None):
    return await client.post(
        "/v1/api/whatsapp/templates",
        json={
            "name": name,
            "language": "en_US",
            "category": "UTILITY",
            "components": components or [BODY],
        },
        headers=headers,
    )


# ---------------------------------------------------------------------------
# Writing a template
# ---------------------------------------------------------------------------

async def test_a_draft_is_stored_and_nothing_is_sent_to_meta(
    client, auth_headers, whatsapp_workspace, monkeypatch
):
    create = AsyncMock()
    monkeypatch.setattr("app.services.whatsapp_template_service.whatsapp_client.create_template", create)

    res = await _draft(client, auth_headers)

    assert res.status_code == 201, res.text
    body = res.json()
    assert body["status"] == "DRAFT"
    assert body["name"] == "order_dispatched"
    assert body["rejection_reason"] is None
    create.assert_not_awaited()


async def test_a_name_meta_would_refuse_is_refused_here(client, auth_headers, whatsapp_workspace):
    res = await _draft(client, auth_headers, name="Order Dispatched")

    assert res.status_code == 400
    assert "lower case letters, digits and underscores" in res.json()["detail"]


async def test_a_body_variable_without_an_example_is_refused(client, auth_headers, whatsapp_workspace):
    components = [{"type": "BODY", "text": "Hi {{1}}, your order is on its way."}]

    res = await _draft(client, auth_headers, components=components)

    assert res.status_code == 400
    assert "example" in res.json()["detail"]


async def test_body_variables_numbered_with_a_gap_are_refused(client, auth_headers, whatsapp_workspace):
    components = [
        {
            "type": "BODY",
            "text": "Hi {{1}}, your order {{3}} is on its way.",
            "example": {"body_text": [["Asha", "A-1024"]]},
        }
    ]

    res = await _draft(client, auth_headers, components=components)

    assert res.status_code == 400
    assert "numbered from {{1}} upwards" in res.json()["detail"]


async def test_a_template_with_no_body_is_refused(client, auth_headers, whatsapp_workspace):
    res = await _draft(
        client, auth_headers, components=[{"type": "FOOTER", "text": "Northstar"}]
    )

    assert res.status_code == 400
    assert "exactly one BODY" in res.json()["detail"]


async def test_the_same_name_and_language_twice_is_a_conflict(
    client, auth_headers, whatsapp_workspace
):
    assert (await _draft(client, auth_headers)).status_code == 201

    second = await _draft(client, auth_headers)

    assert second.status_code == 409
    assert "already has a template" in second.json()["detail"]


# ---------------------------------------------------------------------------
# Submitting, and what Meta answers
# ---------------------------------------------------------------------------

async def test_submitting_stores_metas_id_and_leaves_it_pending(
    client, auth_headers, whatsapp_workspace, monkeypatch
):
    draft = (await _draft(client, auth_headers)).json()

    create = AsyncMock(return_value={"id": "meta-tpl-1", "status": "PENDING"})
    monkeypatch.setattr("app.services.whatsapp_template_service.whatsapp_client.create_template", create)

    res = await client.post(
        f"/v1/api/whatsapp/templates/{draft['id']}/submit", headers=auth_headers
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "PENDING"
    assert body["meta_template_id"] == "meta-tpl-1"
    assert body["submitted_at"] is not None
    assert create.await_args.kwargs["waba_id"] == "109900000000002"
    assert create.await_args.kwargs["name"] == "order_dispatched"


async def test_submitting_without_a_business_account_is_refused(
    client, auth_headers, whatsapp_workspace, db_session, monkeypatch
):
    draft = (await _draft(client, auth_headers)).json()
    whatsapp_workspace.wa_business_account_id = None
    db_session.add(whatsapp_workspace)
    db_session.commit()

    create = AsyncMock()
    monkeypatch.setattr("app.services.whatsapp_template_service.whatsapp_client.create_template", create)

    res = await client.post(
        f"/v1/api/whatsapp/templates/{draft['id']}/submit", headers=auth_headers
    )

    assert res.status_code == 400
    assert "WhatsApp Business Account" in res.json()["detail"]
    create.assert_not_awaited()


async def test_a_business_account_id_that_is_not_a_number_is_refused(
    client, auth_headers, whatsapp_workspace, db_session, monkeypatch
):
    """
    The id goes into a URL path, so a value carrying a slash would point the
    request at a different Graph endpoint with this workspace's token.
    """
    draft = (await _draft(client, auth_headers)).json()
    whatsapp_workspace.wa_business_account_id = "../me/messages"
    db_session.add(whatsapp_workspace)
    db_session.commit()

    create = AsyncMock()
    monkeypatch.setattr("app.services.whatsapp_template_service.whatsapp_client.create_template", create)

    res = await client.post(
        f"/v1/api/whatsapp/templates/{draft['id']}/submit", headers=auth_headers
    )

    assert res.status_code == 400
    assert "not a number" in res.json()["detail"]
    create.assert_not_awaited()


async def test_a_pending_template_cannot_be_submitted_again(
    client, auth_headers, whatsapp_workspace, monkeypatch, db_session
):
    draft = (await _draft(client, auth_headers)).json()
    row = db_session.get(WhatsAppTemplate, draft["id"])
    row.status = "PENDING"
    db_session.commit()

    res = await client.post(
        f"/v1/api/whatsapp/templates/{draft['id']}/submit", headers=auth_headers
    )

    assert res.status_code == 409
    assert "only a draft or a rejected template" in res.json()["detail"]


async def test_metas_refusal_is_kept_in_metas_words(
    client, auth_headers, whatsapp_workspace, monkeypatch
):
    draft = (await _draft(client, auth_headers)).json()

    create = AsyncMock(
        side_effect=WhatsAppAPIError(
            message="Invalid parameter: name already exists", code=100, status_code=400
        )
    )
    monkeypatch.setattr("app.services.whatsapp_template_service.whatsapp_client.create_template", create)

    res = await client.post(
        f"/v1/api/whatsapp/templates/{draft['id']}/submit", headers=auth_headers
    )

    assert res.status_code == 409
    assert "name already exists" in res.json()["detail"]


async def test_sync_stores_the_status_and_metas_rejection_reason(
    client, auth_headers, whatsapp_workspace, monkeypatch
):
    draft = (await _draft(client, auth_headers)).json()
    assert draft["status"] == "DRAFT"

    listing = AsyncMock(
        return_value={
            "data": [
                {
                    "id": "meta-tpl-1",
                    "name": "order_dispatched",
                    "language": "en_US",
                    "status": "REJECTED",
                    "rejected_reason": "INVALID_FORMAT: the body has no call to action",
                }
            ]
        }
    )
    monkeypatch.setattr("app.services.whatsapp_template_service.whatsapp_client.list_templates", listing)

    res = await client.post("/v1/api/whatsapp/templates/sync", headers=auth_headers)

    assert res.status_code == 200, res.text
    assert res.json() == {"checked": 1, "updated": 1}

    listed = (await client.get("/v1/api/whatsapp/templates", headers=auth_headers)).json()
    row = next(t for t in listed if t["name"] == "order_dispatched")
    assert row["status"] == "REJECTED"
    assert "INVALID_FORMAT" in row["rejection_reason"]


async def test_sync_leaves_a_template_meta_does_not_list_alone(
    client, auth_headers, whatsapp_workspace, monkeypatch
):
    await _draft(client, auth_headers)
    listing = AsyncMock(return_value={"data": []})
    monkeypatch.setattr("app.services.whatsapp_template_service.whatsapp_client.list_templates", listing)

    res = await client.post("/v1/api/whatsapp/templates/sync", headers=auth_headers)

    assert res.json() == {"checked": 1, "updated": 0}
    listed = (await client.get("/v1/api/whatsapp/templates", headers=auth_headers)).json()
    assert listed[0]["status"] == "DRAFT"


async def test_another_workspaces_template_is_not_found(
    client, auth_headers, whatsapp_workspace, make_workspace_user, headers_for, db_session
):
    other = make_workspace_user(role="admin")
    foreign = WhatsAppTemplate(
        tenant_id=other.tenant_id,
        name="their_template",
        language="en_US",
        category="UTILITY",
        status="DRAFT",
        components=[BODY],
    )
    db_session.add(foreign)
    db_session.commit()

    res = await client.post(
        f"/v1/api/whatsapp/templates/{foreign.id}/submit", headers=auth_headers
    )

    assert res.status_code == 404


# ---------------------------------------------------------------------------
# What the registry stops, at send time
# ---------------------------------------------------------------------------

async def test_a_rejected_template_cannot_be_sent(
    client, auth_headers, whatsapp_workspace, consented_customer, db_session, monkeypatch
):
    draft = (await _draft(client, auth_headers)).json()
    row = db_session.get(WhatsAppTemplate, draft["id"])
    row.status = "REJECTED"
    row.rejection_reason = "INVALID_FORMAT: the body has no call to action"
    db_session.commit()

    send = AsyncMock(return_value={"messages": [{"id": "wamid.never"}]})
    monkeypatch.setattr("app.api.whatsapp.whatsapp_client.send_template_async", send)

    res = await client.post(
        "/v1/api/whatsapp/send-template",
        json={"to": "+919000000001", "template_name": "order_dispatched"},
        headers=auth_headers,
    )

    assert res.status_code == 409
    assert "INVALID_FORMAT" in res.json()["detail"]
    send.assert_not_awaited()


async def test_an_approved_template_is_sent(
    client, auth_headers, whatsapp_workspace, consented_customer, db_session, monkeypatch
):
    draft = (await _draft(client, auth_headers)).json()
    row = db_session.get(WhatsAppTemplate, draft["id"])
    row.status = "APPROVED"
    db_session.commit()

    send = AsyncMock(return_value={"messages": [{"id": "wamid.ok"}]})
    monkeypatch.setattr("app.api.whatsapp.whatsapp_client.send_template_async", send)

    res = await client.post(
        "/v1/api/whatsapp/send-template",
        json={"to": "+919000000001", "template_name": "order_dispatched"},
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    assert send.await_count == 1


# ---------------------------------------------------------------------------
# The 24-hour customer service window
# ---------------------------------------------------------------------------

async def test_a_free_form_message_outside_the_window_is_refused(
    client, auth_headers, whatsapp_workspace, consented_customer, db_session, monkeypatch
):
    # They wrote in, but three days ago.
    message = ChatService(db_session).save_incoming(
        whatsapp_workspace.id, "+919000000001", "Is the flat still available?"
    )
    message.created_at = datetime.now(timezone.utc) - timedelta(days=3)
    db_session.add(message)
    db_session.commit()

    send = AsyncMock(return_value={"messages": [{"id": "wamid.never"}]})
    monkeypatch.setattr("app.api.whatsapp.whatsapp_client.send_text_message", send)

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+919000000001", "message": "Just checking in."},
        headers=auth_headers,
    )

    assert res.status_code == 409
    assert "24 hours" in res.json()["detail"]
    send.assert_not_awaited()


async def test_a_contact_who_never_wrote_cannot_be_messaged_freely(
    client, auth_headers, whatsapp_workspace, consented_customer, monkeypatch
):
    send = AsyncMock(return_value={"messages": [{"id": "wamid.never"}]})
    monkeypatch.setattr("app.api.whatsapp.whatsapp_client.send_text_message", send)

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+919000000001", "message": "Hello there."},
        headers=auth_headers,
    )

    assert res.status_code == 409
    send.assert_not_awaited()


async def test_a_reply_inside_the_window_is_sent(
    client, auth_headers, whatsapp_workspace, consented_customer, db_session, monkeypatch
):
    ChatService(db_session).save_incoming(
        whatsapp_workspace.id, "+919000000001", "Is the flat still available?"
    )

    send = AsyncMock(return_value={"messages": [{"id": "wamid.ok"}]})
    monkeypatch.setattr("app.api.whatsapp.whatsapp_client.send_text_message", send)

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+919000000001", "message": "Yes, it is."},
        headers=auth_headers,
    )

    assert res.status_code == 200, res.text
    assert send.await_count == 1


async def test_the_window_is_per_workspace(
    client, auth_headers, whatsapp_workspace, consented_customer, db_session,
    make_workspace_user, headers_for, monkeypatch,
):
    """
    Another workspace's inbound message does not open this one's window.
    """
    other = make_workspace_user(role="admin")
    ChatService(db_session).save_incoming(
        other.tenant_id, "+919000000001", "Writing to a different business."
    )

    send = AsyncMock(return_value={"messages": [{"id": "wamid.never"}]})
    monkeypatch.setattr("app.api.whatsapp.whatsapp_client.send_text_message", send)

    res = await client.post(
        "/v1/api/whatsapp/send-text",
        json={"to_number": "+919000000001", "message": "Hello."},
        headers=auth_headers,
    )

    assert res.status_code == 409
    send.assert_not_awaited()
