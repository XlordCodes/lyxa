# app/api/ai_query.py
"""
Module: AI Query API
Context: Pod C - AI Access.

One endpoint: ask a question about this workspace's records.

It is read-only by construction. The functions behind it only select, so there
is nothing here that can change a record, and the route depends on
``require_viewer`` because reading is all it does.

The tenant comes from the authenticated user and is handed to the query service
directly. The request body has the question and, optionally, the id of the
conversation it belongs to: there is no tenant, no filter, no function name and
no history a caller can supply.

The conversation id is opaque and the server mints it. The client holds it and
nothing else, because the turns behind it are read from ``ai_calls`` on the
server. A client that could send the history could also invent it, and the
assistant would then be answering from a past nobody had.
"""

import logging
import re
import secrets
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.permissions import require_viewer
from app.database import get_db
from app.models.auth import User
from app.services.ai_quota import AIQuotaExceeded, consume
from app.services.ai_cost import AIBudgetExceeded
from app.services.ai_query_service import ask

router = APIRouter()
logger = logging.getLogger(__name__)


CONVERSATION_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
PAGE_TYPES = ("contact", "lead", "deal")


class PageContext(BaseModel):
    """
    The record the question was asked from: a type and an id, nothing more.

    The client cannot send a name, a filter or a customer id of its own: it says
    which page it is on, and the server looks that record up in the caller's
    workspace. A stale or foreign id resolves to nothing and is reported as not
    used, rather than quietly becoming context for somebody else's records.
    """

    type: str = Field(..., max_length=16)
    id: int = Field(..., ge=1)


class AskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    # The page the question was asked from, if any.
    context: Optional[PageContext] = None
    # The panel's conversation, if it has one. Absent means this question stands
    # alone, which is what every question did before the panel kept a thread.
    conversation_id: Optional[str] = Field(None, max_length=64)


class AskResponse(BaseModel):
    text: str
    status: str
    function: Optional[str] = None
    arguments: Optional[Dict[str, Any]] = None
    columns: List[str] = Field(default_factory=list)
    rows: List[List[str]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    note: Optional[str] = None
    # What ran, in words a person uses. The function name stays for tracing and
    # is never shown. An advisory answer names every function it used.
    label: Optional[str] = None
    tools: List[str] = Field(default_factory=list)
    call_id: Optional[int] = None
    latency_ms: int = 0
    conversation_id: str
    carried: List[str] = Field(default_factory=list)
    # One entry per row: the page that record opens, or null where the app has
    # no page for it. Never a link to something the caller cannot already see.
    links: List[Optional[str]] = Field(default_factory=list)
    # The context, as a sentence about the customer rather than a dump of keys.
    context_note: Optional[str] = None
    dropped: List[str] = Field(default_factory=list)


@router.post("/ask", response_model=AskResponse)
def ask_question(
    payload: AskRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    Answer a question from this workspace's records, and show the rows behind it.
    """
    if not settings.OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="AI Service not configured (Missing API Key).")

    try:
        consume(current_user.tenant_id)
    except AIQuotaExceeded as e:
        raise HTTPException(
            status_code=429,
            detail=str(e),
            headers={"Retry-After": str(e.retry_after)},
        )

    conversation_id = payload.conversation_id
    if conversation_id is not None and not CONVERSATION_ID.match(conversation_id):
        raise HTTPException(status_code=422, detail="That conversation id is not one this server issues.")
    if conversation_id is None:
        conversation_id = secrets.token_hex(12)

    page_type = None
    page_id = None
    if payload.context is not None:
        if payload.context.type not in PAGE_TYPES:
            raise HTTPException(status_code=422, detail="That is not a page this assistant can read.")
        page_type, page_id = payload.context.type, payload.context.id

    try:
        result = ask(
            db,
            tenant_id=current_user.tenant_id,
            user_id=current_user.id,
            question=payload.question.strip(),
            conversation_id=conversation_id,
            page_type=page_type,
            page_id=page_id,
            # The assistant answers with the caller's role, so a viewer is not
            # handed the ledger through a question instead of a screen.
            role=current_user.role.name if current_user.role else None,
        )
    except AIBudgetExceeded as e:
        # The ceiling is the workspace's own, so the message says what it has
        # spent and when the total starts again rather than only "forbidden".
        raise HTTPException(status_code=429, detail=str(e))

    return AskResponse(
        text=result.text,
        status=result.status,
        function=result.function,
        arguments=result.arguments,
        columns=result.columns,
        rows=result.rows,
        row_count=result.row_count,
        truncated=result.truncated,
        note=result.note,
        label=result.label,
        tools=result.labels,
        call_id=result.call_id,
        latency_ms=result.latency_ms,
        conversation_id=conversation_id,
        carried=result.carried,
        dropped=result.dropped,
        links=result.links,
        context_note=result.context_note,
    )
