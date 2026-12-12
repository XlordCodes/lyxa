# tests/integration/test_ai_followup.py
"""
The panel's conversation state, end to end, with a scripted model.

A follow-up question only works if the turn before it is still in play. These
tests pin down what "in play" means and, more importantly, what it must never
mean: a customer, period or stage from an earlier turn applying to a question
that names a different one.

The model is scripted, so the assertions are about the machinery around it: the
turns read back from ``ai_calls``, the block the model is given, and the refusal
when it submits a carried value the new question ruled out.
"""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.models.activity import Activity
from app.models.ai_call import AiCall
from app.models.crm import Contact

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

    def last_system_prompt(self):
        return self.requests[-1]["messages"][0]["content"]


class StubClient:
    def __init__(self, script):
        self.completions = _Completions(script)
        self.chat = SimpleNamespace(completions=self.completions)


def tool_call(name, arguments, call_id="call_1"):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=_Message(None, [_ToolCall(call_id, name, json.dumps(arguments))]))]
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


# --- a workspace with two customers ---------------------------------------

def _workspace(db, make_workspace_user, names=("Priya Sharma", "Beta Customer")):
    user = make_workspace_user()
    contacts = []
    for name in names:
        contact = Contact(tenant_id=user.tenant_id, name=name, owner_id=user.id)
        db.add(contact)
        db.commit()
        db.refresh(contact)
        # Something on the timeline, so a history question has rows to answer from.
        db.add(
            Activity(
                tenant_id=user.tenant_id,
                channel="email",
                direction="inbound",
                occurred_at=datetime.now(timezone.utc),
                subject=f"Note about {name}",
                body=f"A message from {name}.",
                contact_id=contact.id,
            )
        )
        db.commit()
        contacts.append(contact)
    return user, contacts


async def _ask(client, headers, question, conversation_id=None):
    body = {"question": question}
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    return await client.post("/v1/api/ai/ask", json=body, headers=headers)


# --- a question on its own is still independent ----------------------------

async def test_a_question_with_no_conversation_carries_nothing(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contacts = _workspace(db_session, make_workspace_user)
    stub = model(tool_call("list_deals", {}), says("No deals yet."))

    res = await _ask(client, headers_for(user), "what deals do we have?")

    assert res.status_code == 200, res.text
    body = res.json()
    assert "Earlier in this conversation" not in stub.completions.last_system_prompt()
    assert body["carried"] == []
    # The server hands back an id anyway, so the next question can join it.
    assert body["conversation_id"]
    record = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).one()
    assert record.conversation_id == body["conversation_id"]


# --- a follow-up that refers back ------------------------------------------

async def test_a_follow_up_is_given_the_earlier_question_and_the_customer(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, contacts = _workspace(db_session, make_workspace_user)
    priya = contacts[0]

    first = model(
        tool_call("contact_timeline", {"contact_id": priya.id}),
        says("Four entries: a deal and three messages."),
    )
    res = await _ask(client, headers_for(user), "what have we discussed with Priya Sharma?")
    assert res.status_code == 200, res.text
    conversation_id = res.json()["conversation_id"]

    second = model(
        tool_call("contact_timeline", {"contact_id": priya.id}),
        says("The same four entries, newest first."),
    )
    res = await _ask(client, headers_for(user), "which of those is biggest?", conversation_id)

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "answered"
    assert body["conversation_id"] == conversation_id

    prompt = second.completions.last_system_prompt()
    assert "Earlier in this conversation" in prompt
    assert "what have we discussed with Priya Sharma?" in prompt
    assert f"contact_id {priya.id}" in prompt
    assert "Priya Sharma" in prompt
    assert body["carried"] == [f"customer: Priya Sharma (contact_id {priya.id})"]


async def test_a_follow_up_that_names_the_same_customer_keeps_it(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, contacts = _workspace(db_session, make_workspace_user)
    priya = contacts[0]

    model(tool_call("contact_timeline", {"contact_id": priya.id}), says("Four entries."))
    res = await _ask(client, headers_for(user), "what have we discussed with Priya Sharma?")
    conversation_id = res.json()["conversation_id"]

    second = model(
        tool_call("contact_timeline", {"contact_id": priya.id}),
        says("Still four entries."),
    )
    res = await _ask(client, headers_for(user), "and what about Priya?", conversation_id)

    assert res.status_code == 200, res.text
    assert res.json()["status"] == "answered"
    assert f"contact_id {priya.id}" in second.completions.last_system_prompt()


# --- the part that must not happen -----------------------------------------

async def test_a_follow_up_naming_another_customer_is_not_answered_about_the_first(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """
    The model is given the earlier customer and told to ignore it when the
    question names someone else. This is the case where it does not listen: the
    call it makes would put one customer's history under a question about
    another, so it is refused instead of answered.
    """
    user, contacts = _workspace(db_session, make_workspace_user)
    priya, beta = contacts

    model(tool_call("contact_timeline", {"contact_id": priya.id}), says("Four entries for Priya."))
    res = await _ask(client, headers_for(user), "what have we discussed with Priya Sharma?")
    conversation_id = res.json()["conversation_id"]

    # The model reuses Priya's id even though the question names Beta.
    second = model(
        tool_call("contact_timeline", {"contact_id": priya.id}),
        says("Here is Priya's history."),
    )
    res = await _ask(client, headers_for(user), "what did we discuss with Beta Customer?", conversation_id)

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "bad_arguments"
    assert body["rows"] == []
    assert "different customer" in body["text"]
    assert "Priya's history" not in body["text"]
    assert f"contact_id {priya.id}" not in second.completions.last_system_prompt()
    assert body["dropped"], "the refusal should say what it did not use"

    record = (
        db_session.query(AiCall)
        .filter(AiCall.tenant_id == user.tenant_id, AiCall.conversation_id == conversation_id)
        .order_by(AiCall.id.desc())
        .first()
    )
    assert record.outcome == "bad_arguments"
    assert "context conflict" in (record.error or "")


async def test_a_follow_up_naming_a_period_does_not_reuse_the_old_dates(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contacts = _workspace(db_session, make_workspace_user)
    october = {"basis": "won", "date_from": "2026-10-01", "date_to": "2026-10-31"}

    model(tool_call("revenue_for_period", october), says("Nothing was won in October."))
    res = await _ask(client, headers_for(user), "how much did we win in October?")
    conversation_id = res.json()["conversation_id"]

    # "and last month?" is not October. Submitting October again is refused.
    model(tool_call("revenue_for_period", october), says("Nothing was won last month."))
    res = await _ask(client, headers_for(user), "and last month?", conversation_id)

    body = res.json()
    assert body["status"] == "bad_arguments"
    assert "different period" in body["text"]
    assert body["rows"] == []


async def test_a_follow_up_naming_a_period_can_answer_with_dates_it_worked_out(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contacts = _workspace(db_session, make_workspace_user)
    model(
        tool_call("revenue_for_period", {"basis": "won", "date_from": "2026-10-01", "date_to": "2026-10-31"}),
        says("One deal won in October."),
    )
    res = await _ask(client, headers_for(user), "how much did we win in October?")
    conversation_id = res.json()["conversation_id"]

    model(
        tool_call("revenue_for_period", {"basis": "won", "date_from": "2026-09-01", "date_to": "2026-09-30"}),
        says("Nothing was won in September."),
    )
    res = await _ask(client, headers_for(user), "and the month before?", conversation_id)

    body = res.json()
    assert body["status"] in ("answered", "empty")
    assert body["dropped"], "the October period should be reported as not used"
    assert "earlier period" in " ".join(body["dropped"])


# --- the window is this workspace's, this user's ---------------------------

async def test_another_users_conversation_id_reads_nothing(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    owner, contacts = _workspace(db_session, make_workspace_user)
    priya = contacts[0]

    model(tool_call("contact_timeline", {"contact_id": priya.id}), says("Four entries."))
    res = await _ask(client, headers_for(owner), "what have we discussed with Priya Sharma?")
    conversation_id = res.json()["conversation_id"]

    stranger, _ = _workspace(db_session, make_workspace_user, names=("Someone Else",))
    second = model(tool_call("list_deals", {}), says("Nothing."))
    res = await _ask(client, headers_for(stranger), "which of those is biggest?", conversation_id)

    assert res.status_code == 200, res.text
    prompt = second.completions.last_system_prompt()
    assert "Earlier in this conversation" not in prompt
    assert "Priya" not in prompt
    assert res.json()["carried"] == []


async def test_a_customer_deleted_since_the_earlier_turn_is_dropped(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, contacts = _workspace(db_session, make_workspace_user)
    priya = contacts[0]

    model(tool_call("contact_timeline", {"contact_id": priya.id}), says("Four entries."))
    res = await _ask(client, headers_for(user), "what have we discussed with Priya Sharma?")
    conversation_id = res.json()["conversation_id"]

    db_session.delete(priya)
    db_session.commit()

    second = model(tool_call("list_deals", {}), says("Nothing."))
    res = await _ask(client, headers_for(user), "which of those is biggest?", conversation_id)

    assert res.status_code == 200, res.text
    assert res.json()["carried"] == []
    assert "no longer in this workspace" in " ".join(res.json()["dropped"])
    assert f"contact_id {priya.id}" not in second.completions.last_system_prompt()


async def test_a_conversation_id_that_is_not_one_this_server_issues_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contacts = _workspace(db_session, make_workspace_user)
    model(tool_call("list_deals", {}), says("Nothing."))

    res = await _ask(client, headers_for(user), "what deals do we have?", "not an id!")

    assert res.status_code == 422


async def test_a_very_long_conversation_stays_bounded(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """
    Six turns, and the prompt still holds a handful of them, not all of them.
    """
    user, contacts = _workspace(db_session, make_workspace_user)
    priya = contacts[0]
    conversation_id = None

    words = ["zero", "one", "two", "three", "four", "five"]
    for index in range(6):
        model(tool_call("contact_timeline", {"contact_id": priya.id}), says(f"Answer {words[index]}."))
        res = await _ask(
            client,
            headers_for(user),
            f"what have we discussed with Priya Sharma, take {['zero','one','two','three','four','five'][index]}?",
            conversation_id,
        )
        assert res.status_code == 200, res.text
        conversation_id = res.json()["conversation_id"]

    second = model(tool_call("contact_timeline", {"contact_id": priya.id}), says("Again."))
    await _ask(client, headers_for(user), "which of those is biggest?", conversation_id)

    prompt = second.completions.last_system_prompt()
    assert "take five" in prompt
    assert "take zero" not in prompt
    assert len(prompt) < 4000


async def test_the_conversation_id_is_recorded_with_the_question(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    user, _contacts = _workspace(db_session, make_workspace_user)
    model(tool_call("list_deals", {}), says("Nothing."))

    res = await _ask(client, headers_for(user), "what deals do we have?", "abc123def456")
    assert res.status_code == 200, res.text

    record = db_session.query(AiCall).filter(AiCall.tenant_id == user.tenant_id).one()
    assert record.conversation_id == "abc123def456"
    assert record.created_at <= datetime.now(timezone.utc)


async def test_a_partial_answer_still_puts_its_customer_in_play(
    client: AsyncClient, db_session, make_workspace_user, headers_for, model
):
    """
    A stopped answer still looked at somebody, so the next question means them.

    The loop runs out of turns here, so the first answer comes back "partial"
    with the rows shown. The user reads those rows and asks about the same
    customer; the follow-up has to know which customer that was.
    """
    user, contacts = _workspace(db_session, make_workspace_user)
    priya = contacts[0]

    from app.services.ai_query_service import MAX_MODEL_TURNS

    model(
        *[
            tool_call("contact_timeline", {"contact_id": priya.id}, call_id=f"call_{n}")
            for n in range(MAX_MODEL_TURNS)
        ]
    )
    res = await _ask(client, headers_for(user), "what have we discussed with Priya Sharma?")
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "partial"
    conversation_id = res.json()["conversation_id"]

    second = model(
        tool_call("contact_timeline", {"contact_id": priya.id}),
        says("Four entries."),
    )
    res = await _ask(client, headers_for(user), "which of those is biggest?", conversation_id)

    assert res.status_code == 200, res.text
    assert f"contact_id {priya.id}" in second.completions.last_system_prompt(), (
        "a partial answer's customer has to carry into the next question"
    )
