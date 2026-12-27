# app/models/quote.py
"""
A price offered, before it is money owed.

The reason this is its own record rather than a draft invoice: a quote has a life
an invoice does not. It expires, it can be declined, and the same customer may ask
for three of them before accepting one. Modelling that as a draft invoice means
every "what did we quote them in March" question is answered by guessing which
drafts were real.

What it deliberately shares with an invoice: the line shape. A quote that
converts has to produce an invoice whose lines are the quote's lines, so the
columns are the same ones `invoice_items` uses, and the conversion calls the
invoice issuer rather than copying its arithmetic.

`invoice_id` is the whole audit of a conversion: set once, and a second attempt is
refused by naming the invoice the quote already became.
"""

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.sql import func

from app.database import Base

DRAFT = "draft"
SENT = "sent"
ACCEPTED = "accepted"
DECLINED = "declined"
EXPIRED = "expired"

STATUSES = (DRAFT, SENT, ACCEPTED, DECLINED, EXPIRED)


class Quote(Base):
    """One offer to one customer, with the date it stops being one."""

    __tablename__ = "quotes"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)

    #: The workspace's own serial, assigned when the quote is written.
    number = Column(String(24), nullable=True)
    #: Who it is for. The company is what the document addresses; the contact is
    #: the person who asked for it, and both are optional because a quote can be
    #: written before either exists in the workspace.
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="SET NULL"), nullable=True)
    contact_id = Column(Integer, ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)

    status = Column(String(16), nullable=False, server_default=text("'draft'"))
    valid_until = Column(Date, nullable=True)
    currency = Column(String(3), nullable=False, server_default=text("'INR'"))

    subtotal = Column(Numeric(12, 2), nullable=False, server_default=text("0"))
    tax_total = Column(Numeric(12, 2), nullable=False, server_default=text("0"))
    total_amount = Column(Numeric(12, 2), nullable=False, server_default=text("0"))

    notes = Column(Text, nullable=True)
    #: The invoice this quote became. Set once, on conversion.
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True)
    #: How many times the offer has been changed. Starts at 1, and a client
    #: sends the number it read back with an edit so two people cannot
    #: silently overwrite each other.
    revision = Column(Integer, nullable=False, default=1, server_default=text("1"))
    #: When somebody told the product they had sent it. With updated_at beside
    #: it, "edited after it was sent" is a fact on the row rather than a guess.
    last_sent_at = Column(DateTime(timezone=True), nullable=True)
    #: The revision that was last marked sent. Comparing revisions is what makes
    #: "edited after it was sent" a fact rather than a comparison of two clocks.
    sent_revision = Column(Integer, nullable=True)
    #: The quote this one replaces. An accepted quote is frozen, so a change is
    #: a new draft that names what it supersedes: the version the customer agreed
    #: to stays readable, and the new one says which agreement it came from.
    supersedes_id = Column(
        Integer, ForeignKey("quotes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    declined_at = Column(DateTime(timezone=True), nullable=True)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    __table_args__ = (
        Index("uq_quotes_tenant_number", "tenant_id", "number", unique=True,
              postgresql_where=text("number IS NOT NULL")),
        Index("ix_quotes_tenant_status", "tenant_id", "status"),
    )


class QuoteItem(Base):
    """One line of a quote, in the same shape an invoice line has."""

    __tablename__ = "quote_items"

    id = Column(Integer, primary_key=True)
    quote_id = Column(Integer, ForeignKey("quotes.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    description = Column(String, nullable=False)
    quantity = Column(Numeric(12, 3), nullable=False, server_default=text("1"))
    unit_price = Column(Numeric(10, 2), nullable=False)
    hsn_sac = Column(String(8), nullable=True)
    unit = Column(String(16), nullable=True)
    tax_rate_bp = Column(Integer, nullable=False, server_default=text("0"))
    taxable_value = Column(Numeric(12, 2), nullable=True)
    #: The book item this line was priced from, when it names one. SET NULL, so a
    #: removed item leaves the line with the price it was written at.
    price_book_item_id = Column(
        Integer, ForeignKey("price_book_items.id", ondelete="SET NULL"), nullable=True
    )


class QuoteCounter(Base):
    """
    The last quote number this workspace issued in a given year.

    Numbering used to count the workspace's quotes and add one, so deleting a
    draft handed the next quote a number that had already been used. This row is
    incremented atomically instead, and a number is never issued twice.
    """

    __tablename__ = "quote_counters"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False)
    year = Column(String(2), nullable=False)
    last_number = Column(Integer, nullable=False, server_default=text("0"))

    __table_args__ = (
        UniqueConstraint("tenant_id", "year", name="uq_quote_counters_tenant_year"),
    )
