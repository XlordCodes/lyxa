# app/models/company.py
"""
A company as a record, and the link between a company and a person.

Why this exists: the workspace already knew a contact's company as a string in
`custom_fields`. Two contacts at the same firm were two unrelated strings, so
nothing could group by company, and an invoice or a quote had no "bill to" that
was not a copy of a name somebody typed.

The link is a table rather than a column because one person can work at two
firms - the buyer who also runs a side business is not an edge case in a small
market - and because the same person moving on should not delete the history of
where they were.

`is_primary` is the one the record shows first; it is not exclusive in the
database, because "the main one" is a judgement the screen can hold loosely and a
constraint that refuses a second one would block the import that has two.
"""

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.sql import func

from app.database import Base


class Company(Base):
    """One firm in one workspace."""

    __tablename__ = "companies"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    name = Column(String(200), nullable=False)
    #: The registrable domain, lowercased. What a contact's address links on.
    domain = Column(String(200), nullable=True)
    website = Column(String(300), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    #: When this record stopped being a live record, and the record it became.
    #: The same pair contacts carry, for the same reason: a merge moves the
    #: history and leaves a pointer, where a delete would take the history with it.
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    merged_into_id = Column(
        Integer, ForeignKey("companies.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        Index("ix_companies_tenant_deleted", "tenant_id", "deleted_at"),
        # One record per domain per workspace: that is what stops a second
        # "Acme" appearing the moment somebody else types the same address.
        Index(
            "uq_companies_tenant_domain",
            "tenant_id",
            "domain",
            unique=True,
            postgresql_where=text("domain IS NOT NULL"),
        ),
        Index("ix_companies_tenant_name", "tenant_id", "name"),
    )


class ContactCompany(Base):
    """A person at a firm, with the title they gave."""

    __tablename__ = "contact_companies"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    contact_id = Column(Integer, ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False)
    title = Column(String(120), nullable=True)
    is_primary = Column(Boolean, nullable=False, server_default=text("false"))
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("contact_id", "company_id", name="uq_contact_companies_pair"),
        Index("ix_contact_companies_company", "tenant_id", "company_id"),
    )
