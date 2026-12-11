# app/api/vector.py
"""
Module: Vector & Summarization API
Context: Pod C - Module 4 (AI).

One endpoint: summarize a conversation's history.

It used to also expose embedding a single message and searching by raw vector.
Both were a second door into retrieval: the panel and the reply suggester go
through RetrievalService, which embeds the query with the model its rows were
embedded with, and a caller posting its own vector skipped that. Nothing in the
app called either one, so they are gone.

SECURITY: the endpoint requires JWT authentication.
"""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.errors import internal_error
from app.services.summary_service import SummaryService
from app.services.chat_service import ChatService
from app.core.permissions import require_viewer
from app.models.auth import User

router = APIRouter()

@router.get("/summarize/{cid}")
def summarize_conversation(
    cid: int, 
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer())
) -> Dict[str, Any]:
    """
    Generate an AI summary for the given conversation ID.
    
    Uses the ChatService to fetch message history and the SummaryService (OpenAI)
    to generate a concise summary of the interaction.
    
    SECURITY: Requires valid JWT authentication.
    
    Args:
        cid (int): The Conversation ID.
        db (Session): Database session dependency.
        current_user (User): The authenticated user making the request.
        
    Returns:
        dict: The conversation ID and the generated summary text.
    
    Raises:
        HTTPException 500: If the summarization fails.
    """
    # A conversation that is not in the caller's workspace answers 404 here,
    # before the LLM call, so the answer is the same as for an id that never
    # existed and nobody spends a token on it.
    try:
        ChatService(db).get_conversation(current_user.tenant_id, cid)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    try:
        svc = SummaryService(db)
        summary = svc.summarize_conversation(current_user.tenant_id, cid)
        # The service answers with a sentence when it could not summarise. That
        # is a failure, and the screen must not print it inside a summary card
        # where it reads as the summary itself.
        if summary.startswith("Summarization unavailable"):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Summarising is not available right now: the AI service is not "
                    "configured for this workspace. The thread itself is unaffected."
                ),
            )
        return {"conversation_id": cid, "summary": summary}
    except HTTPException:
        # Already the honest answer; do not wrap it into a 500 about failing.
        raise
    except Exception as e:
        raise internal_error(
            "summarize conversation",
            e,
            message="The AI service could not complete this. Nothing was changed.",
        )
