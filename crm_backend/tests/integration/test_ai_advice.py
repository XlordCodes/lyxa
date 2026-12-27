# tests/integration/test_ai_advice.py
"""
Several functions in one turn, and an answer that may advise.

A question can now pull from up to three functions and the reply may explain and
suggest. That freedom has exactly one rule holding it up: every figure in the
reply has to be one a function returned in that same turn. These tests are the
adversarial half of that rule, because the failure it prevents is a confident
sentence about somebody's money with a number in it that nothing produced.

The model is scripted, so what is under test is the machinery: the three-call
budget, the argument validation on each call, the figure check, and the record.
"""

import json
from types import SimpleNamespace

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.models.ai_call import AiCall
from app.models.crm import Contact, Deal, Lead
from app.services.ai_query_service import MAX_TOOL_CALLS, UNVERIFIED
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
        if not self.script:
            raise AssertionError("the model was called more times than the script allows")
        return self.script.pop(0)


class StubClient:
    def __init__(self, script):
        self.completions = _Completions(script)
        self.chat = SimpleNamespace(completions=self.completions)


def calls(*pairs):
    """Several tool calls in one assistant message."""
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=_Message(
                    None,
                    [_ToolCall(f"call_{index}", name, json.dumps(args)) for index, (name, args) in enumerate(pairs)],
                )
            )
        ]
    )


def tool_call(name, arguments):
    return calls((name, arguments))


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


def _workspace(db, make_workspace_user, deal_value_cents=250000):
    user = make_workspace_user()
    contact = Contact(tenant_id=user.tenant_id, name="Priya Sharma", owner_id=user.id)
    db.add(contact)
    db.commit()
    db.refresh(contact)
    lead = Lead(tenant_id=user.tenant_id, name="Priya lead", status="new", owner_id=user.id, contact_id=contact.id)
    db.add(lead)
    db.commit()
    db.refresh(lead)
    db.add(Deal(tenant_id=user.tenant_id, lead_id=lead.id, value_cents=deal_value_cents, stage_id=stage_id_for(db, user.tenant_id, "qualified"), seller_id=user.id))
    db.commit()
    return user, contact


async def _ask(client, headers, question):
    return await client.post("/v1/api/ai/ask", json={"question": question}, headers=headers)


async def test_three_functions_in_one_turn_are_all_named(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contact = _workspace(db_session, make_workspace_user)
    model(
        calls(
            ("list_deals", {}),
            ("unpaid_total", {}),
            ("pipeline_value", {"group_by": "stage"}),
        ),
        says("One deal worth 2,500.00 is open; nothing is owed."),
    )

    res = await _ask(client, headers_for(user), "how are we doing on this deal?")

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "answered"
    # Every function behind the answer, not only the one whose rows are shown.
    assert body["tools"] == ["your deals", "what you are owed", "your open pipeline"]
    record = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).one()
    assert record.outcome == "answered"


async def test_a_figure_no_function_returned_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """
    The model advises, and puts a number in the advice that nothing returned.
    That sentence is exactly the confident-and-wrong case, so it is withheld and
    the rows are shown instead.
    """
    user, _contact = _workspace(db_session, make_workspace_user)
    model(
        tool_call("list_deals", {}),
        says("You should invoice them 75,000 next month to close this out."),
    )

    res = await _ask(client, headers_for(user), "what should I do about this deal?")

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "unverified"
    assert body["text"] == UNVERIFIED
    assert "75,000" not in body["text"]
    assert body["rows"], "the rows that were read are still shown"
    record = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).one()
    assert record.outcome == "unverified"
    assert "75,000" in (record.error or "")


async def test_a_figure_the_rows_did_return_is_accepted(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contact = _workspace(db_session, make_workspace_user, deal_value_cents=250000)
    model(
        tool_call("list_deals", {}),
        says("One deal worth 2,500.00 is qualified. You could move it to proposal."),
    )

    res = await _ask(client, headers_for(user), "what should I do about this deal?")

    body = res.json()
    assert body["status"] == "answered"
    assert "2,500.00" in body["text"]


async def test_advice_about_a_customer_that_does_not_exist_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """
    The adversarial case: ask for advice on a customer that is not there. The
    lookup returns nothing, and the answer must not become a plausible invented
    customer with a plausible number.
    """
    user, _contact = _workspace(db_session, make_workspace_user)
    model(
        tool_call("list_contacts", {"search": "Zorba Textiles"}),
        says("Zorba Textiles owes 12,000 and has gone quiet. Worth a call this week."),
    )

    res = await _ask(client, headers_for(user), "what should I do about Zorba Textiles?")

    body = res.json()
    assert body["status"] == "empty"
    assert body["rows"] == []
    assert "Zorba" not in body["text"]
    assert "12,000" not in body["text"]


async def test_a_fourth_call_is_refused_and_the_first_three_still_answer(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contact = _workspace(db_session, make_workspace_user)
    stub = model(
        calls(
            ("list_deals", {}),
            ("unpaid_total", {}),
            ("pipeline_value", {}),
            ("list_contacts", {}),
        ),
        says("One deal worth 2,500.00 is open."),
    )

    res = await _ask(client, headers_for(user), "summarise the pipeline and the debt")

    body = res.json()
    assert body["status"] == "answered"
    assert len(body["tools"]) <= MAX_TOOL_CALLS
    # The fourth call got an error back rather than running.
    tool_messages = [m for m in stub.completions.requests[-1]["messages"] if m.get("role") == "tool"]
    assert any("limit reached" in (m.get("content") or "") for m in tool_messages)


async def test_each_call_in_a_multi_call_turn_is_validated(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """A bad argument in the second call fails the turn, exactly as it would alone."""
    user, _contact = _workspace(db_session, make_workspace_user)
    model(
        calls(("list_deals", {}), ("list_deals", {"stage": ["invented"]})),
        says("Something."),
    )

    res = await _ask(client, headers_for(user), "what deals are in an invented stage?")

    body = res.json()
    assert body["status"] == "bad_arguments"
    assert "stage" in body["text"]
