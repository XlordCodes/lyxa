# app/models/tag.py
"""
Module: Tags
Context: A label on a contact or a deal.

The cheapest way to group a list. A segment is a rule the server evaluates; a tag
is a decision somebody made about one record, and the two are different things: a
rule cannot say "these are the people I met at the trade fair".

One tag per name per workspace, and one link per tag and record. Two rules, each
the answer to a way this goes wrong:

- **A name is one tag, whatever case it was typed in.** "Chennai" and "chennai"
  are the same label to the person reading the list, so they are one row; the
  uniqueness is enforced on the lowercased name, not on the stored spelling.
- **Attaching the same tag twice is the same fact.** A second link would show the
  label twice and make the count wrong, so the pair is unique.

`record_id` is not a foreign key: one column points at contacts and at deals, and
the service checks the record exists in this workspace before it writes the link.
"""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import relationship

from app.database import Base

#: The record types a tag can go on. A closed pair, checked at the route.
TAG_ENTITIES = ("contact", "deal")

#: The longest name a tag can have. Long enough for "met at the Coimbatore trade
#: fair", short enough to read in a chip on a phone.
MAX_TAG_NAME = 48


class Tag(Base):
    """One label in one workspace."""

    __tablename__ = "tags"

    id = Column(Integer, primary_key=True)

    # Security boundary: a tag belongs to one workspace.
    tenant_id = Column(
        Integer,
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    #: As the person typed it, trimmed and with inner runs of spaces collapsed.
    #: The spelling is kept so the list reads like their list; the uniqueness is
    #: on the lowercased name, so two spellings of one word are one tag.
    name = Column(String(MAX_TAG_NAME), nullable=False)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        # One name per workspace, whatever the case. A functional index rather
        # than a column: there is nothing to keep in step.
        Index("uq_tags_tenant_name", "tenant_id", text("lower(name)"), unique=True),
    )


class TagLink(Base):
    """One tag on one contact or one deal."""

    __tablename__ = "tag_links"

    id = Column(Integer, primary_key=True)

    tenant_id = Column(
        Integer,
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    tag_id = Column(
        Integer, ForeignKey("tags.id", ondelete="CASCADE"), nullable=False, index=True
    )

    #: "contact" or "deal".
    entity = Column(String(16), nullable=False)
    #: The contact's or deal's id. Not a foreign key, because one column points at
    #: two tables; the service checks the record exists in this workspace first.
    record_id = Column(Integer, nullable=False)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    tag = relationship("Tag")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "tag_id", "entity", "record_id", name="uq_tag_link_once"
        ),
        Index("ix_tag_links_record", "tenant_id", "entity", "record_id"),
    )
