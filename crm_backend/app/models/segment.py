# app/models/segment.py
"""
Module: Segments
Context: Campaigns

A saved description of which customers a campaign is for.

The definition is stored as data, not as a query, for one reason: a segment is
something a person can read back, edit and explain to a colleague. It is a small
closed vocabulary of rules (see app/services/segments.py), validated on the way
in, so a stored segment can always be resolved and never means something the
screen did not say.

``name`` is unique per workspace, because two segments called "Regulars" is how
somebody sends the same campaign twice.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint

from app.database import Base


class Segment(Base):
    __tablename__ = "segments"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    name = Column(String(120), nullable=False)

    # {"match": "all" | "any", "rules": [{"field": ..., "op": ..., "value": ...}]}
    definition = Column(JSON, nullable=False)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default="now()",
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default="now()",
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_segments_tenant_name"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Segment {self.name}>"
