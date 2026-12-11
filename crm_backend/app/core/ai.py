# app/core/ai.py
"""
Module: Model Client
Context: Pod C - AI.

One place the OpenAI client is built, because the SDK default is not safe to use.

Its default read timeout is 600 seconds with two retries, so a call that hangs
can occupy a request worker for half an hour while the user waits. The services
that use it also wrap their calls in a tenacity retry, which multiplies it. A
bounded client turns "hangs for thirty minutes" into "fails in thirty seconds",
which is the difference between a slow page and a dead worker.

Settings:

- AI_REQUEST_TIMEOUT_SECONDS (default 30) - one attempt, all phases.
- AI_MAX_RETRIES (default 1) - the SDK's own retries, kept low because the
  service layer already retries with backoff.
"""

import logging
from typing import Optional

from openai import OpenAI

from app.core.config import settings

logger = logging.getLogger(__name__)


def build_client() -> Optional[OpenAI]:
    """The client, or None when no key is configured (callers handle that)."""
    if not settings.OPENAI_API_KEY:
        return None

    return OpenAI(
        api_key=settings.OPENAI_API_KEY,
        base_url=settings.AI_BASE_URL or None,
        timeout=settings.AI_REQUEST_TIMEOUT_SECONDS,
        max_retries=settings.AI_MAX_RETRIES,
    )
