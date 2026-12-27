# tests/integration/test_ai_context_api.py
"""
The page a question was asked from.

The panel can be opened anywhere, and it sends the page with the question: a
type and an id. That is a claim about a record, not a fact, so the server looks
the record up in the caller's workspace and never trusts the client's word for
it. What has to hold:

- a contact page resolves to that contact, without the question naming them;
- a lead or deal page resolves to the customer behind it;
- an id from another workspace resolves to nothing and is reported as not used;
- the page never widens what the caller can see, because every lookup and every
  tool is scoped to the caller's tenant;
- a row that names a record carries a link to the page that opens it.
"""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.models.crm import Contact, Deal, Lead
from tests.stages import stage_id_for


pytestmark = pytest.mark.asyncio


class _Function:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


class _ToolCall:
    def __init__(self, call_id, name, arguments):
        self.id = call_id
        self.type = "function"
        self.function = _Function(name, arguments)


class _Message:
    def __init__(self, content=None, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls or []


class _Completions:
    def __init__(self, script):
        self.script = list(script)
        self.requests = []

    def create(self, **kwargs):
        self.requests.append(kwargs)
        return self.script.pop(0)

    def last_system_prompt(self):
        return self.requests[-1]["messages"][0]["content"]


class StubClient:
    def __init__(self, script):
        self.completions = _Completions(script)
        self.chat = SimpleNamespace(completions=self.completions)


def tool_call(name, arguments):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=_Message(None, [_ToolCall("call_1", name, json.dumps(arguments))]))]
    )


def says(content):
    return SimpleNamespace(choices=[SimpleNamespace(message=_Message(content, []))])


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-not-a-real-key")

    def _install(*script):
        client = StubClient(script)
        monkeypatch.setattr("app.services.ai_query_service.build_client", lambda: client)
        return client

    return _install


def _workspace(db, make_workspace_user, name="Priya Sharma"):
    user = make_workspace_user()
    contact = Contact(tenant_id=user.tenant_id, name=name, owner_id=user.id)
    db.add(contact)
    db.commit()
    db.refresh(contact)
    lead = Lead(
        tenant_id=user.tenant_id,
        name=f"{name} lead",
        status="new",
        owner_id=user.id,
        contact_id=contact.id,
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    deal = Deal(
        tenant_id=user.tenant_id,
        lead_id=lead.id,
        value_cents=100000,
        stage_id=stage_id_for(db, user.tenant_id, "qualified"),
        seller_id=user.id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(deal)
    db.commit()
    db.refresh(deal)
    return user, contact, lead, deal


async def _ask(client, headers, question, context=None):
    body = {"question": question}
    if context is not None:
        body["context"] = context
    return await client.post("/v1/api/ai/ask", json=body, headers=headers)


async def test_a_contact_page_resolves_to_that_contact(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, contact, _lead, _deal = _workspace(db_session, make_workspace_user)
    stub = model(tool_call("contact_timeline", {"contact_id": contact.id}), says("They asked about pricing."))

    res = await _ask(
        client,
        headers_for(user),
        "what did they say about pricing?",
        {"type": "contact", "id": contact.id},
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "answered"
    prompt = stub.completions.last_system_prompt()
    assert f"contact_id {contact.id}" in prompt
    assert "The user is on contact" in prompt
    assert body["carried"] == [f"on this page: Priya Sharma (contact_id {contact.id})"]


async def test_a_lead_page_resolves_to_its_customer(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, contact, lead, _deal = _workspace(db_session, make_workspace_user)
    stub = model(tool_call("contact_timeline", {"contact_id": contact.id}), says("They asked about pricing."))

    res = await _ask(client, headers_for(user), "what did they ask about?", {"type": "lead", "id": lead.id})

    assert res.status_code == 200, res.text
    assert f"contact_id {contact.id}" in stub.completions.last_system_prompt()


async def test_a_deal_page_resolves_to_the_customer_behind_it(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, contact, _lead, deal = _workspace(db_session, make_workspace_user)
    stub = model(tool_call("contact_timeline", {"contact_id": contact.id}), says("They asked about pricing."))

    res = await _ask(client, headers_for(user), "what did they say?", {"type": "deal", "id": deal.id})

    assert res.status_code == 200, res.text
    prompt = stub.completions.last_system_prompt()
    assert f"contact_id {contact.id}" in prompt
    assert f"The user is on deal {deal.id}" in prompt


async def test_a_page_from_another_workspace_is_not_used(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """
    A stale or borrowed id is a claim about a record. It resolves to nothing in
    this workspace, so it is not used and the answer says so.
    """
    owner, contact, _lead, _deal = _workspace(db_session, make_workspace_user, "Someone Else")
    stranger, _c, _l, _d = _workspace(db_session, make_workspace_user, "Stranger")
    stub = model(tool_call("list_deals", {}), says("Nothing."))

    res = await _ask(
        client,
        headers_for(stranger),
        "what did they say about pricing?",
        {"type": "contact", "id": contact.id},
    )

    assert res.status_code == 200, res.text
    body = res.json()
    prompt = stub.completions.last_system_prompt()
    assert f"contact_id {contact.id}" not in prompt
    assert "Someone Else" not in prompt
    assert any("not in this workspace" in reason for reason in body["dropped"])


async def test_a_page_type_this_assistant_does_not_know_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _c, _l, _d = _workspace(db_session, make_workspace_user)
    model(tool_call("list_deals", {}), says("Nothing."))

    res = await _ask(client, headers_for(user), "what is this?", {"type": "invoice", "id": 1})

    assert res.status_code == 422


async def test_the_page_does_not_override_a_question_that_names_someone_else(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, contact, _lead, _deal = _workspace(db_session, make_workspace_user)
    other = Contact(tenant_id=user.tenant_id, name="Anand Textiles", owner_id=user.id)
    db_session.add(other)
    db_session.commit()
    db_session.refresh(other)

    stub = model(tool_call("contact_timeline", {"contact_id": contact.id}), says("Here is the page customer."))

    res = await _ask(
        client,
        headers_for(user),
        "what did we discuss with Anand Textiles?",
        {"type": "contact", "id": contact.id},
    )

    body = res.json()
    assert body["status"] == "bad_arguments"
    assert body["rows"] == []
    assert f"contact_id {contact.id}" not in stub.completions.last_system_prompt()
    assert body["dropped"]


async def test_a_row_that_names_a_contact_carries_a_link_to_it(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, contact, _lead, _deal = _workspace(db_session, make_workspace_user)
    # The id is read before the request: the ask route releases the session for
    # the length of the model call, so an ORM object is not a safe thing to hold
    # across it.
    contact_id = contact.id
    model(tool_call("list_contacts", {}), says("One contact."))

    res = await _ask(client, headers_for(user), "who are my customers?")

    body = res.json()
    assert body["status"] == "answered"
    assert body["links"] == [f"/contacts?contact={contact_id}"]


async def test_a_row_that_names_a_lead_carries_a_link_to_it(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contact, lead, _deal = _workspace(db_session, make_workspace_user)
    lead_id = lead.id
    model(tool_call("list_leads", {}), says("One lead."))

    res = await _ask(client, headers_for(user), "what leads came in?")

    body = res.json()
    assert body["links"] == [f"/pipeline?lead={lead_id}"]


async def test_a_result_with_no_page_carries_no_link(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contact, _lead, _deal = _workspace(db_session, make_workspace_user)
    model(tool_call("pipeline_value", {"group_by": "stage"}), says("Open pipeline by stage."))

    res = await _ask(client, headers_for(user), "what is in the pipeline?")

    body = res.json()
    assert body["status"] == "answered"
    assert body["links"] == [] or all(link is None for link in body["links"])
