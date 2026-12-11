# app/api/ai_query.py
"""
Module: AI Query API
Context: Pod C - AI Access.

One endpoint: ask a question about this workspace's records.

It is read-only by construction. The functions behind it only select, so there
is nothing here that can change a record, and the route depends on
``require_viewer`` because reading is all it does.

The tenant comes from the authenticated user and is handed to the query service
directly. The request body has one field, the question: there is no tenant, no
filter and no function name a caller can supply.
"""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.permissions import require_viewer
from app.database import get_db
from app.models.auth import User
from app.services.ai_quota import AIQuotaExceeded, consume
from app.services.ai_query_service import ask

router = APIRouter()
logger = logging.getLogger(__name__)


class AskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)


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
    call_id: Optional[int] = None
    latency_ms: int = 0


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

    result = ask(
        db,
        tenant_id=current_user.tenant_id,
        user_id=current_user.id,
        question=payload.question.strip(),
    )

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
        call_id=result.call_id,
        latency_ms=result.latency_ms,
    )
