# app/models/embedding.py
"""
Module: Embeddings
Context: Pod C - AI Access.

One table for every vector the assistant can search, whatever it came from: a
WhatsApp message, an email, a calendar event, a note, a transcript.

Replaces ``message_embeddings``, which was keyed to ``chat_messages`` by foreign
key and could therefore only ever hold one channel. A question about a
conversation has to search every channel in one pass, and one table is what makes
that one query instead of one query per channel with its own failure mode.

``source_type`` and ``source_id`` are a plain pair, not a foreign key, because
the row may point at any of several tables. That is a deliberate trade: the
database cannot cascade a delete here, so the embedding cleanup is done in the
same place that deletes a message, and a stale row is a row retrieval skips when
its source no longer resolves.

``model`` and ``dims`` are stored per row so a change of embedding model is
visible in the data rather than assumed from code: two vectors from two models
are not comparable, and a query filters on the model it was embedded with.
"""

from sqlalchemy import Column, DateTime, Index, Integer, String, UniqueConstraint
from sqlalchemy.sql import func
from pgvector.sqlalchemy import Vector

from app.database import Base

EMBEDDING_DIMENSIONS = 1536
EMBEDDING_MODEL = "text-embedding-3-small"

SOURCE_CHAT_MESSAGE = "chat_message"
SOURCE_ACTIVITY = "activity"
SOURCE_TYPES = (SOURCE_CHAT_MESSAGE, SOURCE_ACTIVITY)


class Embedding(Base):
    __tablename__ = "embeddings"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)

    source_type = Column(String(32), nullable=False)
    source_id = Column(Integer, nullable=False)

    model = Column(String(64), nullable=False, default=EMBEDDING_MODEL)
    dims = Column(Integer, nullable=False, default=EMBEDDING_DIMENSIONS)
    embedding = Column(Vector(EMBEDDING_DIMENSIONS), nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        # One vector per source row. Re-embedding updates in place.
        UniqueConstraint("tenant_id", "source_type", "source_id", name="uq_embeddings_source"),
        Index("ix_embeddings_tenant_source", "tenant_id", "source_type"),
    )
