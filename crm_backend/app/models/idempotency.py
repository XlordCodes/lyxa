# app/models/idempotency.py
"""
Module: Idempotency Keys
Context: Outbound sends

One row per (workspace, key). The row is what makes a retry safe: it is written
before the provider is called, and it carries the answer the first request got.
"""

from sqlalchemy import JSON, Column, DateTime, Integer, String, UniqueConstraint, func

from app.database import Base


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint("tenant_id", "key", name="uq_idempotency_keys_tenant_key"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    key = Column(String(128), nullable=False)
    endpoint = Column(String(128), nullable=False)
    # What the first request asked for. A retry with the same key but a
    # different body is a client bug, and sending the wrong message is worse
    # than refusing.
    request_hash = Column(String(64), nullable=False)
    status_code = Column(Integer, nullable=False, server_default="0", default=0)
    response = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
