# tests/integration/test_assistant_refusals.py
"""
What the assistant says when it cannot answer.

A refusal is read by a customer, so it has to be a sentence they can act on: what
happened, what it can do instead, and whether anything was changed. It must never
be a stack trace in prose - an exception class, a driver message, a file path, a
SQL fragment, a provider URL - because those tell the reader nothing they can use
and everything about the inside of the product.

Every path here is driven with a fake provider, so the assertions are about the
sentence rather than about the model.
"""

import json
from types import SimpleNamespace

import pytest

from app.services import ai_query_service

pytestmark = pytest.mark.asyncio

#: What a refusal may never contain, whatever went wrong underneath.
INTERNALS = (
    "Traceback",
    "File \"",
    "Exception",
    "Error:",
    "NoneType",
    "KeyError",
    "AttributeError",
    "TypeError",
    "psycopg2",
    "sqlalchemy",
    "SELECT ",
    "https://",
    "Bearer ",
    "sk-",
)


def _answers(content: str, tool_calls=None):
    class Client:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=content, tool_calls=tool_calls)
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
            )

    return Client()


def _asks_for(name: str, arguments: dict):
    return [
        SimpleNamespace(
            id="call-1",
            function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
        )
    ]


def _assert_readable(text: str) -> None:
    assert text.strip(), "a refusal with no words is not a refusal"
    assert text.rstrip().endswith("."), text
    for internal in INTERNALS:
        assert internal not in text, (internal, text)
    # One sentence is fine, a wall of prose is not: a refusal is read on a phone.
    assert len(text) <= 400, (len(text), text)


async def test_with_no_model_key_it_says_so(db_session, make_workspace_user, monkeypatch):
    me = make_workspace_user()
    monkeypatch.setattr(ai_query_service, "build_client", lambda: None)

    result = ai_query_service.ask(
        db_session, tenant_id=me.tenant_id, user_id=me.id, question="how much is owed?"
    )

    assert result.status == "unavailable"
    _assert_readable(result.text)
    assert "not configured" in result.text


async def test_when_the_provider_cannot_be_reached_it_says_nothing_changed(
    db_session, make_workspace_user
):
    me = make_workspace_user()

    class Dead:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            raise RuntimeError("Connection to https://api.example/v1 failed with Bearer sk-live-123")

    result = ai_query_service.ask(
        db_session, tenant_id=me.tenant_id, user_id=me.id, question="how much is owed?", client=Dead()
    )

    assert result.status == "error"
    _assert_readable(result.text)
    assert "Nothing was changed" in result.text


async def test_a_lookup_it_cannot_run_says_what_to_do_instead(db_session, make_workspace_user):
    me = make_workspace_user()
    client = _answers("", tool_calls=_asks_for("list_everything", {"limit": 5}))

    result = ai_query_service.ask(
        db_session, tenant_id=me.tenant_id, user_id=me.id, question="list everything", client=client
    )

    assert result.status in ("bad_arguments", "no_match")
    _assert_readable(result.text)


async def test_a_question_off_its_list_gets_the_list(db_session, make_workspace_user):
    me = make_workspace_user()
    client = _answers("")

    result = ai_query_service.ask(
        db_session,
        tenant_id=me.tenant_id,
        user_id=me.id,
        question="what is the weather in Chennai?",
        client=client,
    )

    assert result.status in ("no_match", "empty")
    _assert_readable(result.text)
    assert "deals" in result.text or "Nothing matched" in result.text


async def test_an_unverifiable_figure_is_withheld_with_a_next_step(
    db_session, make_workspace_user
):
    me = make_workspace_user()
    # A number in the answer that no tool returned: the sentence is withheld.
    client = _answers("You are owed 4,20,000 rupees.")

    result = ai_query_service.ask(
        db_session, tenant_id=me.tenant_id, user_id=me.id, question="how much is owed?", client=client
    )

    if result.status == "unverified":
        _assert_readable(result.text)
        assert "ask again" in result.text
    else:
        # Answering without a tool is allowed only when there is no figure in it.
        assert "4,20,000" not in result.text
