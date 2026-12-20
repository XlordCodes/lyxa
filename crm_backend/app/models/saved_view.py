# app/models/saved_view.py
"""
Module: Saved Views
Context: The list screens

A filter a person uses more than once, given a name.

It stores the same query the list endpoint already accepts - nothing else. That
is the whole design: a saved view cannot show a list the screen could not show,
because it is not a query language, it is the arguments of one request written
down. A view therefore stays honest when the records change: it is a smart list,
re-resolved every time somebody opens it, not a frozen copy of rows.

``name`` is unique per workspace and screen. Two views called "Hot leads" on the
same screen is how somebody edits the wrong one and loses the filter they meant
to keep.
"""

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint

from app.database import Base


class SavedView(Base):
    __tablename__ = "saved_views"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)

    #: Which list this belongs to: leads, deals or contacts. The vocabulary of
    #: filters depends on it, so the column is part of the identity.
    entity = Column(String(16), nullable=False)
    name = Column(String(80), nullable=False)

    #: The list endpoint's own arguments, validated against that screen's
    #: vocabulary on the way in: {"q": "textile", "statuses": ["new"]}.
    filters = Column(JSON, nullable=False)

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
        CheckConstraint("entity IN ('leads', 'deals', 'contacts')", name="ck_saved_views_entity"),
        UniqueConstraint("tenant_id", "entity", "name", name="uq_saved_views_tenant_entity_name"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<SavedView {self.entity}:{self.name}>"
