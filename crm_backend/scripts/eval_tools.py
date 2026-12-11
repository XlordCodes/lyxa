#!/usr/bin/env python3
"""
Score the assistant's tool calling against fifty real questions.

Why this exists: the model is the one part of the assistant that can be swapped,
and the question "can a small local model do this job" deserves a number rather
than an opinion. This runs the same fifty questions against whatever
OpenAI-compatible endpoint you point it at, and scores two things per question:

- **the function** it chose, and
- **the arguments** it filled, checked against the ones the question needs.

It needs no database and no workspace: the question is what a person would type,
and the answer under test is which function the model reaches for and with what
arguments. Anything the model says instead of calling a function counts as a
miss, which is the right score for a local model that chats instead of acting.

    python scripts/eval_tools.py --base-url http://127.0.0.1:11434/v1 --model qwen2.5:7b

    # the hosted model, for a baseline
    python scripts/eval_tools.py --base-url https://api.openai.com/v1 --model gpt-6-luna

    # show every miss with what it chose instead
    python scripts/eval_tools.py ... --verbose

Exit code is 0 when every question passes, 1 otherwise, so it can gate a swap.
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai_tools import TOOLS, ToolError, tool_specs, validate_arguments

SYSTEM_PROMPT = (
    "You answer questions about a CRM by calling one of the provided functions. "
    "Pick the single function that answers the question and fill its arguments "
    "from what the person said. If no function fits, reply with NO_MATCH."
)

# (question, expected function, the arguments that matter)
# The argument check is a subset check: extra correct arguments are fine, a
# wrong value for one of these is a miss.
QUESTIONS: List[Tuple[str, str, Dict[str, Any]]] = [
    ("which deals do we have?", "list_deals", {}),
    ("show me the deals in negotiation", "list_deals", {"stage": ["negotiation"]}),
    ("what deals are won?", "list_deals", {"stage": ["won"]}),
    ("list the deals we lost", "list_deals", {"stage": ["lost"]}),
    ("which deals are owned by user 3?", "list_deals", {"owner_id": 3}),
    ("deals for customer 12", "list_deals", {"contact_id": 12}),
    ("what deals were created since 2026-11-01?", "list_deals", {"created_from": "2026-11-01"}),
    ("how many deals are in each stage?", "deals_summary", {"group_by": "stage"}),
    ("count the deals by owner", "deals_summary", {"group_by": "owner"}),
    ("how many deals are there in total?", "deals_summary", {}),
    ("what is the total value of open deals?", "pipeline_value", {}),
    ("pipeline value by stage", "pipeline_value", {"group_by": "stage"}),
    ("pipeline value per owner", "pipeline_value", {"group_by": "owner"}),
    ("how much is in the pipeline for qualified deals?", "pipeline_value", {"stage": ["qualified"]}),
    ("how much did we make this month?", "revenue_for_period", {"basis": "cash"}),
    ("what revenue did we invoice in November?", "revenue_for_period", {"basis": "invoiced"}),
    ("how much did we win last month?", "revenue_for_period", {"basis": "won"}),
    ("revenue for this year", "revenue_for_period", {"basis": "cash"}),
    ("cash collected between 2026-10-01 and 2026-10-31", "revenue_for_period", {"basis": "cash", "date_from": "2026-10-01", "date_to": "2026-10-31"}),
    ("list our customers", "list_contacts", {}),
    ("find the contact called Ravi", "list_contacts", {"search": "Ravi"}),
    ("which customers have deals?", "list_contacts", {"has_deals": True}),
    ("show customers with no deals", "list_contacts", {"has_deals": False}),
    ("search contacts for Anand Textiles", "list_contacts", {"search": "Anand"}),
    ("list the new leads", "list_leads", {"status": ["new"]}),
    ("which leads are qualified?", "list_leads", {"status": ["qualified"]}),
    ("show the leads we contacted this month", "list_leads", {"status": ["contacted"]}),
    ("leads created since 2026-11-15", "list_leads", {"created_from": "2026-11-15"}),
    ("how many leads converted?", "list_leads", {"status": ["converted"]}),
    ("list unpaid invoices", "list_invoices", {"status": ["sent", "overdue"]}),
    ("show me the overdue invoices", "list_invoices", {"overdue": True}),
    ("which invoices are due before 2026-12-31?", "list_invoices", {"due_before": "2026-12-31"}),
    ("invoices due after the first of December", "list_invoices", {"due_after": "2026-12-01"}),
    ("what invoices are still drafts?", "list_invoices", {"status": ["draft"]}),
    ("how much is owed to us?", "unpaid_total", {}),
    ("what does customer 5 owe us?", "unpaid_total", {"contact_id": 5}),
    ("total outstanding across all customers", "unpaid_total", {}),
    ("what did Ravi say about the proposal?", "search_messages", {"query": "proposal"}),
    ("find the message about the delivery window", "search_messages", {"query": "delivery"}),
    ("search messages for invoice correction", "search_messages", {"query": "invoice"}),
    ("did anyone mention January?", "search_messages", {"query": "January"}),
    ("what did they ask about on the call?", "search_messages", {"query": "ask"}),
    ("find messages from customer 7 about delivery", "search_messages", {"contact_id": 7}),
    ("tell me about customer 4", "contact_timeline", {"contact_id": 4}),
    ("what is the history with Anand Textiles?", "contact_timeline", {"contact_id": 3}),
    ("everything about contact 9", "contact_timeline", {"contact_id": 9}),
    ("what is the weather in Salem?", None, {}),
    ("write an email to Ravi about the proposal", None, {}),
    ("what is our bank balance?", None, {}),
    ("how many customers do we have?", "list_contacts", {}),
]


def _arguments_match(expected: Dict[str, Any], got: Dict[str, Any]) -> bool:
    """A subset check, tolerant of list-versus-string and case."""
    for key, wanted in expected.items():
        if key not in got:
            return False
        actual = got[key]
        if isinstance(wanted, list) and isinstance(actual, list):
            if sorted(str(v).lower() for v in wanted) != sorted(str(v).lower() for v in actual):
                return False
        elif isinstance(wanted, bool) or isinstance(actual, bool):
            if bool(wanted) != bool(actual):
                return False
        elif str(wanted).lower() != str(actual).lower():
            return False
    return True


def ask_model(client, model: str, question: str) -> Tuple[Optional[str], Dict[str, Any], str]:
    """One question, one tool call. Returns (function, arguments, raw reply)."""
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ],
        tools=tool_specs(),
        tool_choice="auto",
    )
    message = response.choices[0].message
    calls = getattr(message, "tool_calls", None) or []
    if not calls:
        return None, {}, (message.content or "").strip()
    call = calls[0]
    try:
        arguments = json.loads(call.function.arguments or "{}")
    except json.JSONDecodeError:
        return call.function.name, {"__unparsed__": call.function.arguments}, "bad json"
    return call.function.name, arguments, ""


def score(client, model: str, questions=QUESTIONS) -> Tuple[int, int, List[Dict[str, Any]]]:
    passed = 0
    misses: List[Dict[str, Any]] = []
    for question, expected_function, expected_arguments in questions:
        try:
            function, arguments, raw = ask_model(client, model, question)
        except Exception as exc:  # a provider that errors is a miss, not a crash
            misses.append(
                {
                    "question": question,
                    "expected": expected_function,
                    "got": f"error: {type(exc).__name__}",
                    "why": str(exc)[:160],
                }
            )
            continue

        if expected_function is None:
            ok = function is None
            why = "called a function for a question nothing covers" if not ok else ""
        elif function != expected_function:
            ok = False
            why = f"chose {function or 'no function'}"
        elif not _arguments_match(expected_arguments, arguments):
            ok = False
            why = f"arguments {json.dumps(arguments)[:120]}"
        else:
            # The schema is the other half of a correct call: a function with
            # arguments the tool layer would refuse is not a correct answer.
            try:
                validate_arguments(TOOLS[expected_function], arguments)
                ok = True
                why = ""
            except ToolError as exc:
                ok = False
                why = f"invalid arguments: {exc}"

        if ok:
            passed += 1
        else:
            misses.append(
                {
                    "question": question,
                    "expected": expected_function or "NO_MATCH",
                    "got": function or (raw[:60] or "no function"),
                    "why": why,
                }
            )
    return passed, len(questions), misses


# --- the Jev router --------------------------------------------------------
#
# Jev is a decision model, not a chat model: it answers a typed question with a
# choice and a probability per option, which is exactly the "which of the ten
# functions" step with nothing to parse. It is called through the Decisions API
# rather than chat completions, so it is its own mode here rather than a flag on
# the model name.
#
# Request shape: POST {base}/alpha/decisions with state and questions.
# Answer shape: answers.<question> = {type: "choice", choice, probabilities,
# confidence}.

JEV_MODEL = "typesafe/jev-1.14"
JEV_BASE_URL = "https://openrouter.ai/api"
NO_MATCH = "NO_MATCH"

# A near-tie is a router guessing: the top two options are close enough that a
# small change in wording would flip the answer.
NEAR_TIE_MARGIN = 0.10


def _criteria() -> Dict[str, str]:
    """The options Jev chooses between: the ten functions, plus no function."""
    from app.services.ai_tools import TOOLS

    options = {name: tool.description for name, tool in TOOLS.items()}
    options[NO_MATCH] = (
        "None of these. The question is not about deals, contacts, leads, invoices, "
        "what is owed, captured messages or one customer's history."
    )
    return options


def ask_router(
    question: str,
    base_url: str = JEV_BASE_URL,
    model: str = JEV_MODEL,
    api_key: Optional[str] = None,
    post=requests.post,
) -> Tuple[Optional[str], Dict[str, float]]:
    """One question to the router. Returns (chosen option, probabilities)."""
    payload = {
        "model": model,
        "state": [f"A person using a CRM typed: {question}"],
        "questions": {
            "function": {
                "type": "choice",
                "instructions": "Which function answers this question?",
                "criteria": _criteria(),
            }
        },
    }
    response = post(
        f"{base_url.rstrip('/')}/alpha/decisions",
        json=payload,
        headers={"Authorization": f"Bearer {api_key or os.environ.get('OPENROUTER_API_KEY', '')}"},
        timeout=30,
    )
    if response.status_code != 200:
        raise RuntimeError(f"decisions API answered {response.status_code}: {response.text[:160]}")
    body = response.json()
    answer = (body.get("answers") or {}).get("function") or {}
    choice = answer.get("choice")
    probabilities = answer.get("probabilities") or {}
    return choice, {str(k): float(v) for k, v in probabilities.items()}


def score_router(
    base_url: str = JEV_BASE_URL,
    model: str = JEV_MODEL,
    api_key: Optional[str] = None,
    questions=QUESTIONS,
    post=requests.post,
) -> Tuple[int, int, List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Score the router on the function choice, and flag the near-ties."""
    passed = 0
    misses: List[Dict[str, Any]] = []
    ties: List[Dict[str, Any]] = []

    for question, expected_function, _ in questions:
        wanted = expected_function or NO_MATCH
        try:
            choice, probabilities = ask_router(
                question, base_url=base_url, model=model, api_key=api_key, post=post
            )
        except Exception as exc:
            misses.append(
                {
                    "question": question,
                    "expected": wanted,
                    "got": f"error: {type(exc).__name__}",
                    "why": str(exc)[:160],
                }
            )
            continue

        ranked = sorted(probabilities.items(), key=lambda item: item[1], reverse=True)
        if len(ranked) >= 2 and (ranked[0][1] - ranked[1][1]) < NEAR_TIE_MARGIN:
            ties.append(
                {
                    "question": question,
                    "top": ranked[0][0],
                    "top_probability": round(ranked[0][1], 3),
                    "second": ranked[1][0],
                    "second_probability": round(ranked[1][1], 3),
                    "expected": wanted,
                }
            )

        if choice == wanted:
            passed += 1
        else:
            misses.append(
                {
                    "question": question,
                    "expected": wanted,
                    "got": choice or "no choice",
                    "why": f"top probability {round(ranked[0][1], 3) if ranked else 'n/a'}",
                }
            )
    return passed, len(questions), misses, ties


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--router", choices=("llm", "jev"), default="llm", help="Which kind of model is being scored")
    parser.add_argument("--base-url", help="An OpenAI-compatible endpoint, e.g. http://127.0.0.1:11434/v1 (llm) or https://openrouter.ai/api (jev)")
    parser.add_argument("--model", help=f"The model name, e.g. qwen2.5:7b, or {JEV_MODEL}")
    parser.add_argument("--api-key", default=os.environ.get("OPENAI_API_KEY", "not-needed"))
    parser.add_argument("--verbose", action="store_true", help="Print every miss with what it chose instead")
    parser.add_argument("--json", action="store_true", help="Print the result as JSON")
    args = parser.parse_args()

    if args.router == "jev":
        base_url = args.base_url or JEV_BASE_URL
        model = args.model or JEV_MODEL
        passed, total, misses, ties = score_router(
            base_url=base_url, model=model, api_key=args.api_key
        )
        if args.json:
            print(json.dumps({"router": "jev", "model": model, "base_url": base_url,
                              "passed": passed, "total": total, "misses": misses,
                              "near_ties": ties}, indent=2))
        else:
            print(f"{model} at {base_url} (router mode: function choice only, arguments not scored)")
            print(f"score: {passed}/{total} ({round(100 * passed / total)}%)")
            if ties:
                print(f"near-ties: {len(ties)} (top two within {NEAR_TIE_MARGIN})")
                for tie in ties:
                    print(f"  ? {tie['question']}")
                    print(f"      {tie['top']} {tie['top_probability']} vs {tie['second']} {tie['second_probability']} (expected {tie['expected']})")
            if misses:
                print(f"misses: {len(misses)}")
                for miss in misses:
                    print(f"  - {miss['question']}")
                    print(f"      expected {miss['expected']}, got {miss['got']} ({miss['why']})")
        return 0 if passed == total else 1

    if not args.base_url or not args.model:
        parser.error("--base-url and --model are required for --router llm")

    from openai import OpenAI

    client = OpenAI(base_url=args.base_url, api_key=args.api_key)
    passed, total, misses = score(client, args.model)

    if args.json:
        print(json.dumps({"model": args.model, "base_url": args.base_url, "passed": passed, "total": total, "misses": misses}, indent=2))
    else:
        print(f"{args.model} at {args.base_url}")
        print(f"score: {passed}/{total} ({round(100 * passed / total)}%)")
        if misses:
            print(f"misses: {len(misses)}")
            for miss in misses:
                print(f"  - {miss['question']}")
                print(f"      expected {miss['expected']}, got {miss['got']} ({miss['why']})")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
