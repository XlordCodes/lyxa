# tests/unit/test_eval_tools.py
"""
The fifty-question eval's scoring, without a provider.

The eval is what makes "can a small local model do this" a measurement instead of
an opinion, so the measurement itself has to be right: a right function with
wrong arguments is a miss, a chat reply where a call was needed is a miss, and a
question nothing covers scores only when the model says so rather than guessing.

A scripted client stands in for the model, the way the ask tests do.
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "eval_tools.py"


def _load():
    spec = importlib.util.spec_from_file_location("eval_tools", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


eval_tools = _load()


class _Client:
    """A client whose answers are scripted per question, in order."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        reply = self.replies.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(message=reply)])


def _call(name, arguments):
    return SimpleNamespace(
        content=None,
        tool_calls=[
            SimpleNamespace(
                id="call_1",
                type="function",
                function=SimpleNamespace(name=name, arguments=arguments),
            )
        ],
    )


def _text(content):
    return SimpleNamespace(content=content, tool_calls=[])


def test_a_right_function_with_right_arguments_scores():
    questions = [("show me the deals in negotiation", "list_deals", {"stage": ["negotiation"]})]
    client = _Client([_call("list_deals", '{"stage": ["negotiation"]}')])

    passed, total, misses = eval_tools.score(client, "test-model", questions)

    assert (passed, total, misses) == (1, 1, [])


def test_a_right_function_with_wrong_arguments_is_a_miss():
    questions = [("show me the deals in negotiation", "list_deals", {"stage": ["negotiation"]})]
    client = _Client([_call("list_deals", '{"stage": ["won"]}')])

    passed, total, misses = eval_tools.score(client, "test-model", questions)

    assert passed == 0
    assert misses[0]["expected"] == "list_deals"
    assert "arguments" in misses[0]["why"]


def test_the_wrong_function_is_a_miss():
    questions = [("how many deals are in each stage?", "deals_summary", {"group_by": "stage"})]
    client = _Client([_call("list_deals", "{}")])

    passed, _, misses = eval_tools.score(client, "test-model", questions)

    assert passed == 0
    assert "chose list_deals" in misses[0]["why"]


def test_arguments_outside_the_schema_are_a_miss():
    questions = [("which deals are won?", "list_deals", {"stage": ["won"]})]
    # tenant_id is not in any schema: a model that sends one has gone off the list.
    client = _Client([_call("list_deals", '{"stage": ["won"], "tenant_id": 2}')])

    passed, _, misses = eval_tools.score(client, "test-model", questions)

    assert passed == 0
    assert "invalid arguments" in misses[0]["why"]


def test_a_question_nothing_covers_scores_only_when_the_model_says_so():
    questions = [("what is the weather in Salem?", None, {})]
    quiet = _Client([_text("NO_MATCH")])
    chatty = _Client([_call("list_deals", "{}")])

    assert eval_tools.score(quiet, "m", questions)[0] == 1
    assert eval_tools.score(chatty, "m", questions)[0] == 0


def test_a_provider_error_is_a_miss_not_a_crash():
    questions = [("which deals do we have?", "list_deals", {})]

    class _Boom(_Client):
        def _create(self, **kwargs):
            raise RuntimeError("connection refused")

    passed, total, misses = eval_tools.score(_Boom([]), "m", questions)

    assert passed == 0
    assert total == 1
    assert "error" in misses[0]["got"]


def test_the_real_question_set_is_fifty_and_covers_every_function():
    questions = eval_tools.QUESTIONS
    assert len(questions) == 50
    from app.services.ai_tools import TOOLS

    covered = {expected for _, expected, _ in questions if expected}
    assert covered == set(TOOLS)
    # And some questions that no function answers, so a model that always calls
    # one cannot score 50/50.
    assert any(expected is None for _, expected, _ in questions)
