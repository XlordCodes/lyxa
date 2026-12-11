# app/api/aiclient.py
"""
Module: AI Client API
Context: Pod C - AI Access

Direct interface to the LLM provider (OpenAI).
Used for ad-hoc generation tasks not covered by specific services.
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
import openai
from app.core.ai import build_client
from app.core.permissions import require_member
from app.core.errors import internal_error
from app.models import User
from app.core.config import settings
from app.services.ai_quota import AIQuotaExceeded, consume

router = APIRouter()

class PromptRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=2000)
    max_tokens: int = Field(150, ge=10, le=500)

@router.post("/generate")
def generate_text(
    request: PromptRequest,
    current_user: User = Depends(require_member()) # Security Check
):
    """
    Direct interface to OpenAI GPT.
    Requires Authentication.
    """
    if not settings.OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="AI Service not configured (Missing API Key).")

    # The key is the platform's, so this workspace's daily share is checked
    # before a single token is spent.
    try:
        consume(current_user.tenant_id)
    except AIQuotaExceeded as e:
        raise HTTPException(
            status_code=429,
            detail=str(e),
            headers={"Retry-After": str(e.retry_after)},
        )

    # The shared client, not a fresh one: the SDK default is a 600 second
    # timeout with two retries, and this route is the one place a hung call
    # would be invisible to the person waiting for it.
    client = build_client()
    if client is None:  # pragma: no cover - guarded by the key check above
        raise HTTPException(status_code=503, detail="AI Service not configured (Missing API Key).")

    try:
        response = client.chat.completions.create(
            model=settings.AI_MODEL,
            messages=[
                # The old prompt called this a CRM assistant while it had no
                # access to the CRM, which is how a model ends up inventing a
                # revenue figure. It is a general model, and it says so.
                {
                    "role": "system",
                    "content": (
                        "You are a general-purpose writing assistant. You have no access to "
                        "the user's CRM records: you cannot see contacts, deals, invoices or "
                        "revenue, and you must say so plainly if asked about them rather than "
                        "inventing an answer."
                    ),
                },
                {"role": "user", "content": request.prompt}
            ],
            max_tokens=request.max_tokens,
            temperature=0.7
        )
        
        return {"text": response.choices[0].message.content.strip()}
        
    except openai.RateLimitError as e:
        raise HTTPException(
            status_code=429, 
            detail="AI provider rate limit exceeded or out of credits. Please back off and try again later."
        )
    except openai.AuthenticationError as e:
        raise HTTPException(
            status_code=401, 
            detail="Invalid AI API Key."
        )
    except openai.APIError as e:
        raise internal_error(
            "AI provider call",
            e,
            message="The AI provider failed. Nothing was changed.",
        )
    except Exception as e:
        raise internal_error(
            "AI provider call",
            e,
            message="The AI provider failed. Nothing was changed.",
        )