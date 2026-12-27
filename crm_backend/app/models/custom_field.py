# app/models/custom_field.py
"""
Module: Custom Field Definition
Context: The fields a workspace says its records carry.

Contacts and companies already have a `custom_fields` JSON column, and that is
where the values stay: it is what the lists, the exports and the segment builder
already read. What was missing is the other half - a definition that says which
keys exist, what each one holds and what a valid value looks like. Without it a
value is a string somebody typed under a key somebody guessed, and two spellings
of one field become two fields.

A definition is soft-deleted rather than removed: the values under it stay on the
records that carry them, and a workspace that deletes a field has not deleted what
it recorded.
"""

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.database import Base


class CustomFieldDefinition(Base):
    """One field a workspace defined for its contacts or its companies."""

    __tablename__ = "custom_field_definitions"

    id = Column(Integer, primary_key=True)

    # Security boundary: a workspace's fields are its own vocabulary.
    tenant_id = Column(
        Integer,
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # "contact" or "company": which record type the field belongs to.
    entity = Column(String(16), nullable=False)

    # The key the value is stored under in custom_fields. Lower-case, no spaces:
    # it is an identifier, and the label is what a person reads.
    key = Column(String(64), nullable=False)
    label = Column(String(120), nullable=False)

    # text | number | date | boolean | select. A closed list, checked at the route.
    field_type = Column(String(16), nullable=False)

    # For a select: the choices, as a list of strings. Empty for every other type.
    options = Column(JSONB, nullable=True)

    required = Column(Boolean, nullable=False, server_default="false")
    position = Column(Integer, nullable=False, server_default="0")

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # One key per record type per workspace, among the live definitions: a
        # deleted field does not stop somebody defining it again.
        Index(
            "uq_custom_field_definitions_tenant_entity_key",
            "tenant_id",
            "entity",
            "key",
            unique=True,
            postgresql_where=deleted_at.is_(None),
        ),
        Index("ix_custom_field_definitions_tenant_entity", "tenant_id", "entity"),
    )
