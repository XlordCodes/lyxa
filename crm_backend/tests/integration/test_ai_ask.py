# tests/integration/test_ai_ask.py
"""
The ask endpoint, with a scripted model standing in for the provider.

The point of these tests is not that the model is clever. It is that whatever
the model says, the answer comes from rows, the record is written, and the
three outcomes (answered, empty, no match) cannot be confused with each other.

The stub replaces the client, not the service: the tool loop, the argument
validation, the row cap and the ai_calls record all run for real.
"""

import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.models.ai_call import AiCall
from app.models.chat import ChatMessage, Conversation
from app.models.crm import Contact, Deal, Lead
from tests.stages import stage_id_for
from app.services.ai_query_service import (
    CANNOT_ANSWER,
    MAX_ANSWER_TOKENS,
    MAX_MODEL_TURNS,
    PARTIAL_ANSWER,
    TRUNCATED_ANSWER,
)

pytestmark = pytest.mark.asyncio


# --- a scripted model ------------------------------------------------------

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


def tool_call(name, arguments, call_id="call_1"):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=_Message(None, [_ToolCall(call_id, name, json.dumps(arguments))]))]
    )


def says(content, finish_reason="stop"):
    """
    A finished answer.

    finish_reason is what the provider says about why it stopped: "stop" means
    the sentence ended, "length" means the token cap cut it.
    """
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=_Message(content, []),
                finish_reason=finish_reason,
            )
        ]
    )


def says_cut(content):
    """An answer the token cap cut off mid-sentence."""
    return says(content, finish_reason="length")


@pytest.fixture
def model(monkeypatch):
    """Install a scripted model and a configured key."""
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-not-a-real-key")

    def _install(*script):
        client = StubClient(script)
        monkeypatch.setattr("app.services.ai_query_service.build_client", lambda: client)
        return client

    return _install


def _workspace_with_a_deal(db, make_workspace_user, label="Alpha"):
    user = make_workspace_user(name=label)
    contact = Contact(tenant_id=user.tenant_id, name=f"{label} Customer", owner_id=user.id)
    db.add(contact)
    db.commit()
    db.refresh(contact)
    lead = Lead(
        tenant_id=user.tenant_id,
        name=f"{label} Lead",
        status="new",
        owner_id=user.id,
        contact_id=contact.id,
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    db.add(
        Deal(
            tenant_id=user.tenant_id,
            lead_id=lead.id,
            value_cents=250000,
            stage_id=stage_id_for(db, user.tenant_id, "qualified"),
            seller_id=user.id,
            created_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    return user, contact, lead


# --- the three outcomes ----------------------------------------------------

async def test_a_question_that_matches_a_function_is_answered_from_rows(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contact, _lead = _workspace_with_a_deal(db_session, make_workspace_user)
    model(tool_call("list_deals", {}), says("One deal, qualified, worth 2,500."))

    res = await client.post(
        "/v1/api/ai/ask", json={"question": "what deals do we have?"}, headers=headers_for(user)
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "answered"
    assert body["function"] == "list_deals"
    assert body["row_count"] == 1
    assert body["rows"][0][1] == "Alpha Lead"
    assert body["text"] == "One deal, qualified, worth 2,500."

    record = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).one()
    assert record.outcome == "answered"
    assert record.function_name == "list_deals"
    assert record.row_count == 1
    assert record.question == "what deals do we have?"
    assert record.user_id == user.id


async def test_nothing_on_the_list_says_so_instead_of_answering(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user = make_workspace_user()
    model(says("NO_MATCH"))

    res = await client.post(
        "/v1/api/ai/ask", json={"question": "what is the weather in Salem?"}, headers=headers_for(user)
    )

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "no_match"
    assert body["text"] == CANNOT_ANSWER
    assert body["rows"] == []


async def test_an_answer_without_a_function_is_not_an_answer(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """
    The old panel let the model answer from nothing. A sentence with no rows
    behind it is exactly the confident-but-wrong case, so it is reported as a
    question the assistant cannot answer, and the invented sentence is dropped.
    """
    user = make_workspace_user()
    model(says("You made $5,000 this month."))

    res = await client.post(
        "/v1/api/ai/ask", json={"question": "how much did we make this month?"}, headers=headers_for(user)
    )

    body = res.json()
    assert body["status"] == "no_match"
    assert "5,000" not in body["text"]
    assert body["rows"] == []

    record = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).one()
    assert record.outcome == "no_match"


async def test_a_function_that_matches_nothing_says_nothing_matched(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contact, _lead = _workspace_with_a_deal(db_session, make_workspace_user)
    model(tool_call("list_deals", {"stage": ["won"]}), says("You won three deals worth 90,000."))

    res = await client.post(
        "/v1/api/ai/ask", json={"question": "what did we win?"}, headers=headers_for(user)
    )

    body = res.json()
    assert body["status"] == "empty"
    assert body["row_count"] == 0
    assert body["rows"] == []
    assert "Nothing matched" in body["text"]
    assert "90,000" not in body["text"]

    record = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).one()
    assert record.outcome == "empty"
    assert record.row_count == 0


# --- refusals --------------------------------------------------------------

async def test_arguments_outside_the_schema_are_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user = make_workspace_user()
    model(tool_call("list_deals", {"tenant_id": 2}))

    res = await client.post(
        "/v1/api/ai/ask", json={"question": "show me deals"}, headers=headers_for(user)
    )

    body = res.json()
    assert body["status"] == "bad_arguments"
    assert body["rows"] == []
    assert "unknown argument" in body["text"]

    record = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).one()
    assert record.outcome == "bad_arguments"
    assert record.arguments == {"tenant_id": 2}


async def test_the_tenant_is_never_offered_to_the_model(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user = _workspace_with_a_deal(db_session, make_workspace_user)[0]
    stub = model(tool_call("list_deals", {}), says("ok"))

    await client.post("/v1/api/ai/ask", json={"question": "deals"}, headers=headers_for(user))

    tools = stub.completions.requests[0]["tools"]
    serialised = json.dumps(tools)
    assert "tenant" not in serialised
    assert "sql" not in serialised


async def test_a_second_workspace_only_sees_its_own_rows(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    _workspace_with_a_deal(db_session, make_workspace_user, "Alpha")
    other = _workspace_with_a_deal(db_session, make_workspace_user, "Bravo")[0]
    model(tool_call("list_deals", {}), says("one deal"))

    res = await client.post(
        "/v1/api/ai/ask", json={"question": "deals"}, headers=headers_for(other)
    )

    body = res.json()
    assert body["row_count"] == 1
    assert body["rows"][0][1] == "Bravo Lead"


async def test_a_viewer_can_ask(client: AsyncClient, db_session, make_workspace_user, headers_for, model):
    from app.core.roles import ROLE_VIEWER

    viewer = make_workspace_user(role=ROLE_VIEWER)
    model(says("NO_MATCH"))

    res = await client.post("/v1/api/ai/ask", json={"question": "deals?"}, headers=headers_for(viewer))
    assert res.status_code == 200, res.text


async def test_without_a_key_it_says_so(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    user = make_workspace_user()

    res = await client.post("/v1/api/ai/ask", json={"question": "deals?"}, headers=headers_for(user))
    assert res.status_code == 503
    assert "not configured" in res.json()["detail"].lower()


async def test_over_the_daily_quota_is_a_429(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    from app.services.ai_quota import AIQuotaExceeded

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-not-a-real-key")
    user = make_workspace_user()

    def _spent(tenant_id):
        raise AIQuotaExceeded(tenant_id, 200, datetime.now(timezone.utc))

    monkeypatch.setattr("app.api.ai_query.consume", _spent)

    res = await client.post("/v1/api/ai/ask", json={"question": "deals?"}, headers=headers_for(user))
    assert res.status_code == 429


async def test_an_empty_question_is_refused_by_the_route(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user = make_workspace_user()
    res = await client.post("/v1/api/ai/ask", json={"question": "x"}, headers=headers_for(user))
    assert res.status_code == 422


async def test_the_loop_stops_and_still_answers_from_what_it_ran(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """
    The rows still come back when the loop stops, but not as an "answered".

    This test used to assert status "answered" here, which was the defect: a
    loop that ran out of turns while still looking was indistinguishable from a
    finished answer. The rows are kept, the state is "partial", and the text says
    the assistant stopped rather than finishing.
    """
    user = _workspace_with_a_deal(db_session, make_workspace_user)[0]
    script = [tool_call("list_deals", {}, f"call_{i}") for i in range(MAX_MODEL_TURNS)]
    model(*script)

    res = await client.post("/v1/api/ai/ask", json={"question": "deals"}, headers=headers_for(user))
    body = res.json()
    assert body["status"] == "partial"
    assert body["row_count"] == 1
    assert body["text"] == PARTIAL_ANSWER


# --- the record ------------------------------------------------------------

async def test_every_outcome_writes_a_record(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user = make_workspace_user()
    model(says("NO_MATCH"), says("NO_MATCH"))

    await client.post("/v1/api/ai/ask", json={"question": "anything?"}, headers=headers_for(user))
    await client.post("/v1/api/ai/ask", json={"question": "anything else?"}, headers=headers_for(user))

    records = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).all()
    assert len(records) == 2
    assert {record.outcome for record in records} == {"no_match"}
    assert all(record.latency_ms is not None for record in records)


# --- an answer the cap cut off ---------------------------------------------

async def test_a_sentence_cut_by_the_token_cap_is_not_shown_as_an_answer(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """
    A half sentence is not an answer.

    The provider says why it stopped. When the reason is the token cap, the
    model did not finish, and showing what it managed to write would read as a
    complete answer that happens to trail off. The rows it read are still
    handed back, and the answer says plainly what happened.
    """
    user, _contact, _lead = _workspace_with_a_deal(db_session, make_workspace_user)
    model(tool_call("list_deals", {}), says_cut("One deal, qualified, and the seller is"))

    res = await client.post(
        "/v1/api/ai/ask", json={"question": "what deals do we have?"}, headers=headers_for(user)
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "truncated"
    assert body["text"] == TRUNCATED_ANSWER
    assert "the seller is" not in body["text"], "the cut sentence must not be passed on"
    # The rows are still the answer's evidence, so the screen can show them.
    assert body["row_count"] == 1
    assert body["rows"][0][1] == "Alpha Lead"

    record = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).one()
    assert record.outcome == "truncated"
    # A truncated call still cost the workspace tokens, so it still has to be
    # priced: a cap that hides spend from the monthly ceiling is worse than none.
    assert record.prompt_tokens is not None
    assert record.completion_tokens is not None


async def test_a_finished_sentence_is_answered_normally(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """The check has to be about the provider's reason, not about the text."""
    user, _contact, _lead = _workspace_with_a_deal(db_session, make_workspace_user)
    model(tool_call("list_deals", {}), says("One deal, qualified, worth 2,500.", finish_reason="stop"))

    res = await client.post(
        "/v1/api/ai/ask", json={"question": "what deals do we have?"}, headers=headers_for(user)
    )

    body = res.json()
    assert body["status"] == "answered"
    assert body["text"] == "One deal, qualified, worth 2,500."


async def test_the_answer_cap_is_the_number_the_code_says_it_is(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """
    The cap is one constant, sent on every call.

    It was 400 and a model that ignored the length rule could hit it
    mid-sentence; 700 is the same request with room for a longer explanation.
    """
    user, _contact, _lead = _workspace_with_a_deal(db_session, make_workspace_user)
    client_stub = model(tool_call("list_deals", {}), says("One deal."))

    await client.post(
        "/v1/api/ai/ask", json={"question": "what deals do we have?"}, headers=headers_for(user)
    )

    assert MAX_ANSWER_TOKENS == 700
    assert all(call["max_tokens"] == MAX_ANSWER_TOKENS for call in client_stub.completions.requests)


# --- a loop that ran out of turns ------------------------------------------

async def test_running_out_of_turns_says_so_instead_of_answering(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """
    A stopped loop is not an answer.

    The scripted model asks for another lookup every turn, so the loop ends
    because it ran out of turns, not because the model finished. Before this the
    user was shown the tool's summary line with status answered, which reads
    exactly like a complete answer.
    """
    user, _contact, _lead = _workspace_with_a_deal(db_session, make_workspace_user)
    # One call per turn, for every turn the loop is allowed.
    model(*[tool_call("list_deals", {}, call_id=f"call_{n}") for n in range(MAX_MODEL_TURNS)])

    res = await client.post(
        "/v1/api/ai/ask", json={"question": "what deals do we have?"}, headers=headers_for(user)
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "partial", "a stopped loop must not report as answered"
    assert body["text"] == PARTIAL_ANSWER
    # The rows it did read are still the evidence, so they come back.
    assert body["row_count"] == 1
    assert body["rows"][0][1] == "Alpha Lead"

    record = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).one()
    assert record.outcome == "partial"
    assert record.prompt_tokens is not None, "a stopped loop still spent tokens"


async def test_a_finished_loop_still_answers(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """The other side of the same check: one lookup, then an answer, is answered."""
    user, _contact, _lead = _workspace_with_a_deal(db_session, make_workspace_user)
    model(tool_call("list_deals", {}), says("One deal, qualified."))

    res = await client.post(
        "/v1/api/ai/ask", json={"question": "what deals do we have?"}, headers=headers_for(user)
    )

    assert res.json()["status"] == "answered"

# --- the record, and the erasure that has to reach it ----------------------
#
# The class: a claim about a table proved by inserting the row by hand. The
# erasure's half was proven on rows the auditor wrote itself, because this route
# answers 503 without a provider key - so nothing showed that a question asked
# here lands a row naming a customer at all. If it did not, the erasure would be
# a promise about a table nothing writes to. This drives the route with the
# scripted model and then erases the customer the question named.

async def test_the_record_names_the_customer_the_question_named_and_the_erasure_clears_it(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user = make_workspace_user()
    phone = "+919400000031"
    contact = Contact(tenant_id=user.tenant_id, name="Asha Rao", phone=phone, owner_id=user.id)
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)

    convo = Conversation(tenant_id=user.tenant_id, customer_number=phone)
    db_session.add(convo)
    db_session.commit()
    db_session.refresh(convo)
    db_session.add(
        ChatMessage(
            tenant_id=user.tenant_id,
            conversation_id=convo.id,
            from_number=phone,
            text="do you ship to Pune?",
            message_id=f"wamid.{uuid.uuid4().hex}",
            created_at=datetime.now(timezone.utc),
        )
    )
    db_session.commit()
    # The ask path closes the session while it waits on the model, so the ids
    # are taken before the request rather than read off a detached instance.
    contact_id = contact.id

    model(says("Nothing in this workspace matches that number."))

    asked = f"what did {phone} last ask about?"
    res = await client.post("/v1/api/ai/ask", json={"question": asked}, headers=headers_for(user))
    assert res.status_code == 200, res.text

    record = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).one()
    assert record.question == asked
    assert phone in record.question, "the record does not name the customer the question named"
    assert record.outcome in ("no_match", "empty", "answered")
    assert record.user_id == user.id
    assert record.expires_at is not None, "a record with no expiry never lets go of the question"

    # A second question, about nobody in particular, to prove the erasure is
    # narrow rather than a blanket clear.
    model(says("Nothing in this workspace matches that."))
    other = await client.post(
        "/v1/api/ai/ask", json={"question": "how many deals are open?"}, headers=headers_for(user)
    )
    assert other.status_code == 200, other.text

    from app.services.erasure_service import ErasureService

    result = ErasureService(db_session).erase_customer(user.tenant_id, contact_id)
    assert result.ai_calls == 1, result

    db_session.expire_all()
    rows = {
        row.question: row
        for row in db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).all()
    }
    cleared = [row for row in rows.values() if row.question is None]
    assert len(cleared) == 1, "the erasure did not clear the question that named the customer"
    kept = cleared[0]
    assert kept.personal_expired_at is not None
    assert kept.outcome in ("no_match", "empty", "answered"), "the audit half went with the personal half"
    assert kept.model == settings.AI_MODEL
    assert "how many deals are open?" in rows, "the erasure cleared a question about nobody in particular"
