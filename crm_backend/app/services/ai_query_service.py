# app/services/ai_query_service.py
"""
Module: AI Query
Context: Pod C - AI Access.

Turns a question into a function call and an answer, and records what happened.

The model never sees the database. It sees ten function descriptions and a
question, it may call at most two of them, and the numbers in the answer come
from the rows those calls returned. The panel shows the same rows, so a wrong
answer is visible as a wrong table rather than as a confident sentence.

Three outcomes are possible, and the caller can tell them apart:

- ``answered``   a function ran and returned rows
- ``empty``      a function ran and matched nothing; the text says so, in our
                 words rather than the model's, so an empty result cannot be
                 dressed up as a finding
- ``no_match``   nothing on the list fits the question; the assistant says it
                 cannot answer instead of answering anyway

Every request writes one ``ai_calls`` row, whatever the outcome. The row keeps
the question, the function, the arguments and the row count. It does not keep
the rows themselves: the record is for tracing a claim, not a second copy of
the workspace's data.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.ai import build_client
from app.core.config import settings
from app.models.ai_call import AiCall
from app.services import ai_context
from app.services.ai_context import ContextConflict, ContextView
from app.services.ai_tools import ToolError, ToolResult, run_tool, tool_specs

logger = logging.getLogger(__name__)

MAX_MODEL_TURNS = 3
MAX_TOOL_CALLS = 2
NO_MATCH = "NO_MATCH"

SYSTEM_PROMPT = (
    "You answer questions about this workspace's CRM records.\n"
    "\n"
    "Rules:\n"
    "- The functions are the only source of facts. Never invent a name, a number or a date.\n"
    "- Call a function whenever the question is about the workspace's records.\n"
    "- If no function can answer the question, reply with exactly NO_MATCH and nothing else.\n"
    "- When you have results, answer in one or two short sentences using only those rows, "
    "and name the filter or period you used.\n"
    "- Amounts are in the workspace's currency. Say so when a row is in another currency.\n"
    "- If the rows are empty, say that nothing matched.\n"
    "- Earlier turns of this conversation may be shown above. They are context, not the "
    "question: if this question names a different customer, period or stage, use the new "
    "one and ignore the earlier value.\n"
)

CANNOT_ANSWER = (
    "I can only answer questions about this workspace's records, and nothing on my list "
    "fits that one. I can report on deals, the pipeline, revenue, contacts, leads, invoices, "
    "what is owed, captured messages, and one customer's history."
)


@dataclass
class AskResult:
    text: str
    status: str
    function: Optional[str] = None
    arguments: Optional[Dict[str, Any]] = None
    columns: List[str] = field(default_factory=list)
    rows: List[List[str]] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    note: Optional[str] = None
    call_id: Optional[int] = None
    latency_ms: int = 0
    conversation_id: Optional[str] = None
    # What earlier turns left in play, and what this question ruled out. Shown so
    # a person can see what the answer assumed, rather than guessing at it.
    carried: List[str] = field(default_factory=list)
    dropped: List[str] = field(default_factory=list)
    # One per row: where that record lives, or None when it has no page.
    links: List[Optional[str]] = field(default_factory=list)
    # What ran, in a person's words: "your deals", "Priya's activity".
    label: Optional[str] = None
    # The conversation context as one sentence about the customer.
    context_note: Optional[str] = None


def _error_text(exc: Exception) -> str:
    """
    The exception, without its payload.

    A provider error can quote the request back, and the request carries the
    user's question. The type and a short message are enough to debug with;
    the rest does not belong in a table that is read by more people than the
    one who asked.
    """
    return f"{type(exc).__name__}: {str(exc)[:200]}"


def _record(
    db: Session,
    *,
    tenant_id: int,
    user_id: Optional[int],
    question: str,
    outcome: str,
    conversation_id: Optional[str] = None,
    function_name: Optional[str] = None,
    arguments: Optional[Dict[str, Any]] = None,
    row_count: Optional[int] = None,
    error: Optional[str] = None,
    latency_ms: Optional[int] = None,
) -> Optional[int]:
    """Write the call record. A failure here never fails the answer."""
    try:
        call = AiCall(
            tenant_id=tenant_id,
            user_id=user_id,
            conversation_id=conversation_id,
            question=question,
            function_name=function_name,
            arguments=arguments,
            row_count=row_count,
            outcome=outcome,
            model=settings.AI_MODEL,
            error=error,
            latency_ms=latency_ms,
        )
        db.add(call)
        db.commit()
        db.refresh(call)
        return call.id
    except Exception:  # pragma: no cover - the record is not worth failing a request for
        logger.exception("could not record an ai_call")
        db.rollback()
        return None


def ask(
    db: Session,
    *,
    tenant_id: int,
    user_id: Optional[int],
    question: str,
    conversation_id: Optional[str] = None,
    page_type: Optional[str] = None,
    page_id: Optional[int] = None,
    client=None,
) -> AskResult:
    """
    Answer one question from the workspace's records.

    ``tenant_id`` is the authenticated caller's. It is passed to every tool and
    is never taken from the model or from the question text.

    With a ``conversation_id``, the last few questions in that conversation are
    read back and put in front of the model, so a follow-up can refer to what
    came before. Without one, the question is answered exactly as independently
    as it was before this existed.
    """
    view: Optional[ContextView] = None
    if conversation_id or (page_type and page_id):
        view = ai_context.build(
            db,
            tenant_id=tenant_id,
            user_id=user_id,
            conversation_id=conversation_id,
            question=question,
            page_type=page_type,
            page_id=page_id,
        )

    result = _ask(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        question=question,
        conversation_id=conversation_id,
        client=client,
        view=view,
    )
    result.conversation_id = conversation_id
    if view is not None:
        result.carried = list(view.carried_labels)
        result.dropped = list(view.dropped_labels)
        result.context_note = view.note
    return result


def _ask(
    db: Session,
    *,
    tenant_id: int,
    user_id: Optional[int],
    question: str,
    conversation_id: Optional[str] = None,
    client=None,
    view: Optional[ContextView] = None,
) -> AskResult:
    started = time.monotonic()
    client = client if client is not None else build_client()

    if client is None:
        latency = int((time.monotonic() - started) * 1000)
        return AskResult(
            text="The assistant is not configured on this deployment: no model key is set, so no question can be answered.",
            status="unavailable",
            latency_ms=latency,
        )

    system_content = SYSTEM_PROMPT
    if view is not None and view.block:
        system_content = f"{SYSTEM_PROMPT}\n{view.block}\n"

    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": system_content},
        {"role": "user", "content": question},
    ]
    executed: List[tuple] = []  # (function name, validated arguments, result)
    executions = 0
    last_text = ""

    for _turn in range(MAX_MODEL_TURNS):
        try:
            response = client.chat.completions.create(
                model=settings.AI_MODEL,
                messages=messages,
                tools=tool_specs(),
                tool_choice="auto",
                temperature=0,
                max_tokens=400,
            )
        except Exception as exc:
            latency = int((time.monotonic() - started) * 1000)
            logger.warning("ai model call failed: %s", exc)
            call_id = _record(
                db,
                tenant_id=tenant_id,
                user_id=user_id,
                conversation_id=conversation_id,
                question=question,
                outcome="error",
                error=_error_text(exc),
                latency_ms=latency,
            )
            return AskResult(
                text="The model could not be reached, so nothing was answered. Nothing was changed.",
                status="error",
                call_id=call_id,
                latency_ms=latency,
            )

        message = response.choices[0].message
        calls = getattr(message, "tool_calls", None) or []

        if not calls:
            last_text = (message.content or "").strip()
            break

        messages.append(
            {
                "role": "assistant",
                "content": message.content or "",
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.function.name,
                            "arguments": call.function.arguments or "{}",
                        },
                    }
                    for call in calls
                ],
            }
        )

        for call in calls:
            if executions >= MAX_TOOL_CALLS:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": json.dumps({"error": "tool call limit reached for this question"}),
                    }
                )
                continue

            try:
                raw_arguments = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": json.dumps({"error": "arguments were not valid JSON"}),
                    }
                )
                executions += 1
                continue

            if view is not None:
                # A carried customer, period or stage is an argument to this
                # question. If the question ruled one out, the call is refused
                # here rather than answered about the wrong record.
                try:
                    view.guard(call.function.name, raw_arguments)
                except ContextConflict as exc:
                    latency = int((time.monotonic() - started) * 1000)
                    call_id = _record(
                        db,
                        tenant_id=tenant_id,
                        user_id=user_id,
                        conversation_id=conversation_id,
                        question=question,
                        outcome="bad_arguments",
                        function_name=call.function.name,
                        arguments=raw_arguments if isinstance(raw_arguments, dict) else None,
                        error=f"context conflict: {exc}",
                        latency_ms=latency,
                    )
                    return AskResult(
                        text=f"I did not run that lookup: {exc}. Ask it with the name and I "
                        "will look that one up. Nothing was changed.",
                        status="bad_arguments",
                        function=call.function.name,
                        call_id=call_id,
                        latency_ms=latency,
                    )

            try:
                result = run_tool(call.function.name, db, tenant_id, raw_arguments)
            except ToolError as exc:
                latency = int((time.monotonic() - started) * 1000)
                call_id = _record(
                    db,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    question=question,
                    outcome="bad_arguments",
                    function_name=call.function.name,
                    arguments=raw_arguments if isinstance(raw_arguments, dict) else None,
                    error=_error_text(exc),
                    latency_ms=latency,
                )
                return AskResult(
                    text=f"I could not run that lookup: {exc}. Nothing was changed.",
                    status="bad_arguments",
                    function=call.function.name,
                    call_id=call_id,
                    latency_ms=latency,
                )

            executions += 1
            executed.append((call.function.name, raw_arguments, result))
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(
                        {
                            "function": call.function.name,
                            "columns": result.columns,
                            "rows": result.rows,
                            "truncated": result.truncated,
                            "note": result.note,
                        },
                        default=str,
                    ),
                }
            )

    latency = int((time.monotonic() - started) * 1000)
    primary = next((item for item in executed if item[2].row_count > 0), executed[0] if executed else None)

    if primary is None:
        if last_text == NO_MATCH or not last_text:
            call_id = _record(
                db,
                tenant_id=tenant_id,
                user_id=user_id,
                conversation_id=conversation_id,
                question=question,
                outcome="no_match",
                latency_ms=latency,
            )
            return AskResult(
                text=CANNOT_ANSWER, status="no_match", call_id=call_id, latency_ms=latency
            )

        # The model answered without calling anything. It had no data, so this
        # is not an answer about the workspace: it is a question outside the
        # list, dressed as one.
        call_id = _record(
            db,
            tenant_id=tenant_id,
            user_id=user_id,
            conversation_id=conversation_id,
            question=question,
            outcome="no_match",
            error="model answered without calling a function",
            latency_ms=latency,
        )
        return AskResult(text=CANNOT_ANSWER, status="no_match", call_id=call_id, latency_ms=latency)

    name, arguments, result = primary

    if result.row_count == 0:
        call_id = _record(
            db,
            tenant_id=tenant_id,
            user_id=user_id,
            conversation_id=conversation_id,
            question=question,
            outcome="empty",
            function_name=name,
            arguments=arguments,
            row_count=0,
            latency_ms=latency,
        )
        return AskResult(
            text="Nothing matched that. I ran the lookup and it returned no rows.",
            status="empty",
            function=name,
            arguments=arguments,
            columns=result.columns,
            rows=[],
            row_count=0,
            note=result.note,
            call_id=call_id,
            latency_ms=latency,
            label=result.label,
        )

    call_id = _record(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        conversation_id=conversation_id,
        question=question,
        outcome="answered",
        function_name=name,
        arguments=arguments,
        row_count=result.row_count,
        latency_ms=latency,
    )
    return AskResult(
        text=last_text or result.summary,
        status="answered",
        function=name,
        arguments=arguments,
        columns=result.columns,
        rows=result.rows,
        row_count=result.row_count,
        truncated=result.truncated,
        note=result.note,
        call_id=call_id,
        latency_ms=latency,
        links=list(result.links)[: len(result.rows)],
        label=result.label,
    )
