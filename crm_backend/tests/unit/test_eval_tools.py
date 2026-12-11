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
import json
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


# --- the Jev router mode ---------------------------------------------------

class _FakeResponse:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code
        self.text = json.dumps(body)

    def json(self):
        return self._body


def _decision(choice, probabilities):
    return _FakeResponse(
        {
            "model": "typesafe/jev-1.14",
            "answers": {
                "function": {
                    "type": "choice",
                    "choice": choice,
                    "probabilities": probabilities,
                    "confidence": max(probabilities.values()),
                }
            },
        }
    )


def test_the_router_request_is_a_choice_over_every_function_plus_no_match():
    sent = {}

    def post(url, json=None, headers=None, timeout=None):
        sent["url"] = url
        sent["json"] = json
        sent["headers"] = headers
        return _decision("list_deals", {"list_deals": 0.9})

    eval_tools.ask_router("which deals do we have?", base_url="https://openrouter.ai/api", api_key="k", post=post)

    assert sent["url"] == "https://openrouter.ai/api/alpha/decisions"
    assert sent["json"]["model"] == eval_tools.JEV_MODEL
    question = sent["json"]["questions"]["function"]
    assert question["type"] == "choice"
    assert set(question["criteria"]) == set(__import__("app.services.ai_tools", fromlist=["TOOLS"]).TOOLS) | {"NO_MATCH"}
    assert sent["headers"]["Authorization"] == "Bearer k"


def test_the_router_scores_the_chosen_function():
    questions = [("which deals do we have?", "list_deals", {})]
    replies = [_decision("list_deals", {"list_deals": 0.92, "list_contacts": 0.08})]

    def post(url, json=None, headers=None, timeout=None):
        return replies.pop(0)

    passed, total, misses, ties = eval_tools.score_router(questions=questions, post=post)

    assert (passed, total, misses) == (1, 1, [])
    # 0.92 against 0.08 is a clear call, so it is not flagged.
    assert ties == []


def test_a_near_tie_is_flagged_as_a_guess():
    questions = [("what did they ask about on the call?", "search_messages", {})]
    replies = [_decision("search_messages", {"search_messages": 0.41, "contact_timeline": 0.39})]

    def post(url, json=None, headers=None, timeout=None):
        return replies.pop(0)

    passed, _, _, ties = eval_tools.score_router(questions=questions, post=post)

    assert passed == 1
    assert len(ties) == 1
    assert ties[0]["top"] == "search_messages"
    assert ties[0]["second"] == "contact_timeline"


def test_the_router_gets_no_match_questions_right_only_by_choosing_no_match():
    questions = [("what is the weather in Salem?", None, {})]

    def right(url, json=None, headers=None, timeout=None):
        return _decision("NO_MATCH", {"NO_MATCH": 0.88, "list_deals": 0.12})

    def wrong(url, json=None, headers=None, timeout=None):
        return _decision("list_deals", {"NO_MATCH": 0.2, "list_deals": 0.8})

    assert eval_tools.score_router(questions=questions, post=right)[0] == 1
    assert eval_tools.score_router(questions=questions, post=wrong)[0] == 0


def test_a_router_error_is_a_miss_not_a_crash():
    questions = [("which deals do we have?", "list_deals", {})]

    def broken(url, json=None, headers=None, timeout=None):
        raise RuntimeError("decisions API answered 402")

    passed, total, misses, ties = eval_tools.score_router(questions=questions, post=broken)

    assert passed == 0 and total == 1
    assert "error" in misses[0]["got"]
    assert ties == []
