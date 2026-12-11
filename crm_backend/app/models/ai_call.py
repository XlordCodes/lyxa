# app/models/ai_call.py
"""
Module: AI Call Record
Context: Pod C - AI Access.

One row per question asked of the assistant, whatever the outcome.

Why this exists: the assistant answers from the workspace's own records, and a
number it gives has to be traceable back to the question, the function that
produced it and how many rows came back. Without a record there is no way to
answer "why did it say that", no way to see which questions the function list
does not cover, and no way to tell a wrong answer from a stale one.

``outcome`` is the honest state of the request:

- ``answered``  a function ran and returned rows
- ``empty``     a function ran and matched nothing
- ``no_match``  no function fitted the question, and the assistant said so
- ``error``     the model or the provider failed
- ``bad_arguments`` the model asked for a function with arguments that do not
  pass validation (the call is refused rather than guessed at)

``arguments`` holds what the model asked for, after validation, so a wrong
answer can be reproduced exactly.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.database import Base


class AiCall(Base):
    __tablename__ = "ai_calls"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)

    # The question as typed, capped by the route before it gets here.
    question = Column(Text, nullable=False)

    function_name = Column(String(64), nullable=True)
    arguments = Column(JSONB, nullable=True)
    row_count = Column(Integer, nullable=True)

    outcome = Column(String(32), nullable=False)
    model = Column(String(64), nullable=True)
    error = Column(Text, nullable=True)
    latency_ms = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_ai_calls_tenant_created", "tenant_id", "created_at"),
    )
