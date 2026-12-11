# app/api/replies.py
"""
Module: AI Reply Suggestions API
Context: Pod C - Module 5 (AI).

Exposes endpoints to:
1. Force sentiment analysis on a specific message.
2. Generate RAG-based reply suggestions for agents using the ReplyService.
"""

from typing import List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.database import get_db
from app.core.errors import internal_error
from app.services.sentiment_service import SentimentService
from app.services.reply_service import AIProviderFailed, ReplyService
from app.services.ai_quota import AIQuotaExceeded
from app.services.audit_service import AuditService
from app.services.chat_service import ChatService
from app.models import ChatMessage, User
from app.core.permissions import require_member

router = APIRouter()

@router.post("/sentiment/{message_id}")
def tag_sentiment(message_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_member())) -> Dict[str, Any]:
    """
    Manually trigger sentiment analysis for a message.
    
    This endpoint utilizes the local SentimentService (Transformer-based) to 
    analyze the text content of a message and update its 'sentiment' column 
    (e.g., 'positive', 'negative', 'neutral').

    Args:
        message_id (int): The primary key of the chat message to analyze.
        db (Session): Database session dependency.

    Returns:
        dict: A dictionary containing the message_id and the detected sentiment label.

    Raises:
        HTTPException 404: If the message_id does not exist in the database.
    """
    # Verify message existence before initializing heavy services
    msg = db.query(ChatMessage).filter(
        ChatMessage.id == message_id,
        ChatMessage.tenant_id == current_user.tenant_id
    ).first()
    if not msg:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail="Message not found"
        )

    # Initialize the service which may lazy-load the model
    svc = SentimentService(db)
    result = svc.analyze_and_store(message_id)
    
    return {"message_id": message_id, "sentiment": result}

@router.post("/replies/{convo_id}")
def suggest_replies(convo_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_member())) -> List[Dict[str, Any]]:
    """
    Generate AI-suggested replies based on conversation history and similar past cases.

    This uses the ReplyService, which performs a RAG (Retrieval Augmented Generation) 
    pipeline:
    1. Fetches recent conversation history.
    2. Searches the Vector DB for semantically similar past resolved messages.
    3. Uses OpenAI GPT to synthesize 3 context-aware reply options.

    Args:
        convo_id (int): The ID of the active conversation.
        db (Session): Database session dependency.

    Returns:
        List[Dict]: A list of suggestion objects, each containing:
            - id: The database ID of the suggestion.
            - suggestion: The text content of the reply.
            - rank: The priority rank (1-3).
    
    Raises:
        HTTPException 500: If the AI service fails or configuration is missing.
    """
    # Not this workspace's conversation means 404, before any AI work runs.
    try:
        ChatService(db).get_conversation(current_user.tenant_id, convo_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    svc = ReplyService(db)

    # An AI that is not configured has not looked at anything. Answering 200
    # with an empty list told the caller "no suggestions", which is a claim
    # about the conversation that nothing here checked. A raw passthrough already
    # answers this case with a 503 and the same sentence.
    if not svc.client:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI Service not configured (Missing API Key).",
        )

    try:
        suggestions = svc.suggest_replies(current_user.tenant_id, convo_id)

        # Serialize the SQLAlchemy objects to a JSON-compatible list
        return [
            {
                "id": s.id, 
                "suggestion": s.suggestion, 
                "rank": s.rank
            } 
            for s in suggestions
        ]

    except AIQuotaExceeded as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(e),
            headers={"Retry-After": str(e.retry_after)},
        )

    except AIProviderFailed as e:
        # The provider was asked and did not answer. An empty list here would
        # read as "there is nothing to suggest", which nothing checked.
        AuditService(db).log_event(
            actor_id=current_user.id,
            entity="Conversation",
            entity_id=convo_id,
            action="ai_replies_failed",
            changes={},
            meta={"reason": "the AI provider failed", "error": str(e)[:500]},
            tenant_id=current_user.tenant_id,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The AI service could not answer just now, so there are no suggestions. "
                "Nothing was sent. Try again in a moment."
            ),
        )

    except Exception as e:
        # Catch-all for AI provider errors, network timeouts, or DB locking issues.
        # The cause goes to the log under the request id, never to the caller.
        raise internal_error(
            "generate AI replies",
            e,
            message="We could not generate replies for that conversation. Nothing was sent.",
        )