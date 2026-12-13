# tests/integration/test_ai_bounds.py
"""
A question cannot cost more than its bounds allow.

One question can be several model calls: the model asks for a function, reads the
rows, and may ask again. That loop is what makes the assistant useful and what
would make a stuck prompt expensive, so it has three ceilings - turns, function
calls and tokens per reply - and this file drives a client that never stops
asking, to check that the ceilings are the thing that stops it rather than luck.

The counters are read from the call record afterwards, because "it stopped" and
"it stopped for the right reason" are different claims.
"""

import json
from types import SimpleNamespace

import pytest

from app.models.ai_call import AiCall
from app.services import ai_query_service

pytestmark = pytest.mark.asyncio


class LoopingClient:
    """A provider that asks for a function on every turn and never answers."""

    def __init__(self):
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls += 1
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="",
                        tool_calls=[
                            SimpleNamespace(
                                id=f"call-{self.calls}",
                                function=SimpleNamespace(
                                    name="list_contacts",
                                    arguments=json.dumps({"limit": 1}),
                                ),
                            )
                        ],
                    )
                )
            ],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
        )


async def test_a_looping_question_stops_at_the_turn_limit(db_session, make_workspace_user):
    me = make_workspace_user()
    client = LoopingClient()

    result = ai_query_service.ask(
        db_session,
        tenant_id=me.tenant_id,
        user_id=me.id,
        question="keep going",
        client=client,
    )

    assert client.calls == ai_query_service.MAX_MODEL_TURNS, (
        f"the model was called {client.calls} times for one question"
    )
    # It still answers honestly rather than hanging or crashing.
    assert result.status in {"answered", "empty", "no_match", "unverified"}, result.status

    row = db_session.query(AiCall).filter(AiCall.tenant_id == me.tenant_id).order_by(AiCall.id.desc()).first()
    assert row is not None
    # Tokens are counted across every turn, so the cost of the loop is visible
    # rather than being the cost of the last call.
    assert row.prompt_tokens == 100 * client.calls
    assert row.completion_tokens == 20 * client.calls


async def test_a_looping_question_runs_no_more_functions_than_the_cap(
    db_session, make_workspace_user, monkeypatch
):
    """
    The function ceiling, separately from the turn ceiling.

    A model can ask for several functions in one turn, so a turn cap alone does
    not bound the work. This counts what actually ran.
    """
    ran = []
    original = ai_query_service.run_tool

    def _counted(name, db, tenant_id, arguments, **kwargs):
        ran.append(name)
        return original(name, db, tenant_id, arguments, **kwargs)

    monkeypatch.setattr(ai_query_service, "run_tool", _counted)

    me = make_workspace_user()
    ai_query_service.ask(
        db_session,
        tenant_id=me.tenant_id,
        user_id=me.id,
        question="keep going",
        client=LoopingClient(),
    )

    assert len(ran) <= ai_query_service.MAX_TOOL_CALLS, ran
    assert len(ran) > 0, "the cap was never reached, so the test proved nothing"


async def test_a_reply_is_bounded_in_length(db_session, make_workspace_user):
    """max_tokens is sent with every model call, so an answer cannot run on."""
    seen = {}

    class _Recording(LoopingClient):
        def _create(self, **kwargs):
            seen.update(kwargs)
            return super()._create(**kwargs)

    me = make_workspace_user()
    ai_query_service.ask(
        db_session,
        tenant_id=me.tenant_id,
        user_id=me.id,
        question="keep going",
        client=_Recording(),
    )

    assert seen.get("max_tokens"), "no token ceiling was sent with the call"
    assert seen["max_tokens"] <= 1000, seen["max_tokens"]
    assert seen.get("temperature") == 0


async def test_an_unanswered_question_still_records_what_it_cost(
    db_session, make_workspace_user
):
    """
    The monthly ceiling is the sum of the call records, so a record with no
    token count is spend the ceiling cannot see.

    A question that matched nothing, or was refused, still reached the model and
    still cost money. This is the case that was missing its cost until the loop
    test above found it.
    """
    class _Empty:
        def __init__(self):
            self.calls = 0
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(
                                content="",
                                tool_calls=[
                                    SimpleNamespace(
                                        id="call-1",
                                        function=SimpleNamespace(
                                            name="list_contacts",
                                            arguments=json.dumps({"search": "no-such-customer-xyz"}),
                                        ),
                                    )
                                ],
                            )
                        )
                    ],
                    usage=SimpleNamespace(prompt_tokens=50, completion_tokens=10),
                )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="Nothing matched.", tool_calls=None))],
                usage=SimpleNamespace(prompt_tokens=30, completion_tokens=5),
            )

    me = make_workspace_user()
    result = ai_query_service.ask(
        db_session,
        tenant_id=me.tenant_id,
        user_id=me.id,
        question="find the customer nobody has",
        client=_Empty(),
    )

    assert result.status == "empty", result.status
    row = db_session.query(AiCall).filter(AiCall.tenant_id == me.tenant_id).order_by(AiCall.id.desc()).first()
    assert row.prompt_tokens == 80, row.prompt_tokens
    assert row.completion_tokens == 15, row.completion_tokens
    assert row.cost_paise is not None, "an empty answer recorded no cost"
