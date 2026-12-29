"""
Money: invoices and the lines on them, payments against them, the history of each change, and the ledger.

Nothing in this module computes a total. The service layer does that and writes
the rows; these classes are the shape of what was written, plus the indexes that
stop two rows from disagreeing: one invoice number per workspace and financial
year, and one row per provider payment reference.
"""

from sqlalchemy import Boolean, BigInteger, Column, Date, Integer, JSON, String, Text, DateTime, ForeignKey, Enum, Numeric, Index, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from datetime import datetime, timezone
from app.database import Base

class Invoice(Base):
    """
    Represents a financial invoice issued to a Contact.
    """
    __tablename__ = "invoices"
    # One number, one workspace, one financial year. The service assigns serials
    # inside the issue transaction; this index is what makes a collision a
    # database error rather than a document a buyer can point at.
    __table_args__ = (
        Index(
            "uq_invoice_tenant_fy_number",
            "tenant_id",
            "financial_year",
            "invoice_number",
            unique=True,
            postgresql_where=text("invoice_number IS NOT NULL"),
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    
    # Link to CRM Contact. Nullable because a customer can be deleted while
    # their invoices stay: the invoice is a money record and keeps the name it
    # was issued under in recipient_name, so the delete does not have to invent a
    # customer to hold the history.
    contact_id = Column(
        Integer, ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    
    # Financials (Using Numeric for money is safer than Float/Int)
    total_amount = Column(Numeric(10, 2), nullable=False)
    currency = Column(String(3), default="USD")
    
    # Status Workflow
    status = Column(String, default="draft", index=True) # draft, sent, paid, overdue, cancelled
    
    # What happened to the last email someone sent for this invoice. Recorded
    # because "sent" at queue time is a claim, and the row has to be able to
    # show the outcome instead of the intention.
    last_email_status = Column(String, nullable=True)  # sent, failed
    last_email_error = Column(Text, nullable=True)
    last_emailed_at = Column(DateTime(timezone=True), nullable=True)

    # Which pay link is live. The link is a signed token rather than a row, so
    # the only way to call one back is to say which one the invoice still
    # honours: the token carries this number, and cancelling a link increments
    # it, which kills every link ever sent for this invoice at once.
    pay_link_version = Column(Integer, nullable=False, default=0, server_default="0")

    # The invoice as the workspace's accounting tool issued it. This product
    # carries the document; it does not issue one, so it keeps no number of its
    # own and these three fields are what the document itself says.
    document_file_id = Column(
        Integer, ForeignKey("stored_files.id", ondelete="SET NULL"), nullable=True
    )
    document_issuer = Column(String(120), nullable=True)
    document_number = Column(String(64), nullable=True)
    document_date = Column(Date, nullable=True)

    # ------------------------------------------------------------------
    # Issued invoices (GST). An invoice is now one of two kinds: imported,
    # where document_number and document_issuer are what somebody else's
    # accounting tool printed, or issued, where invoice_number is ours.
    #
    # Every recipient field is a snapshot taken at issue, not a join to the
    # contact: editing a contact must not rewrite a document already sent.
    # ------------------------------------------------------------------
    invoice_number = Column(String(16), nullable=True)
    financial_year = Column(String(7), nullable=True)
    issued_at = Column(DateTime(timezone=True), nullable=True)
    place_of_supply_state_code = Column(String(2), nullable=True)
    place_of_supply_state_name = Column(String(80), nullable=True)
    tax_treatment = Column(String(16), nullable=True)  # intra_state, inter_state, none
    reverse_charge = Column(Boolean, nullable=False, server_default=text("false"))
    subtotal = Column(Numeric(12, 2), nullable=True)
    tax_total = Column(Numeric(12, 2), nullable=True)
    #: The supplier identity as it stood when this invoice was issued. Read from
    #: the row, not from the workspace, so renaming the business or correcting
    #: its address does not rewrite a document that is already in a customer's
    #: hands. Nullable only for rows that predate the snapshot.
    issuer_name = Column(String(160), nullable=True)
    issuer_gstin = Column(String(15), nullable=True)
    issuer_state_code = Column(String(2), nullable=True)
    issuer_address = Column(Text, nullable=True)

    recipient_name = Column(String(160), nullable=True)
    recipient_gstin = Column(String(15), nullable=True)
    recipient_state_code = Column(String(2), nullable=True)
    recipient_address = Column(Text, nullable=True)
    delivery_state_code = Column(String(2), nullable=True)
    delivery_address = Column(Text, nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    void_reason = Column(String(200), nullable=True)

    #: Set when somebody decided to stop chasing this one by hand.
    chase_stopped_at = Column(DateTime(timezone=True), nullable=True)

    due_date = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    contact = relationship("app.models.crm.Contact", back_populates="invoices")
    items = relationship("InvoiceItem", back_populates="invoice", cascade="all, delete-orphan")
    payments = relationship("Payment", back_populates="invoice")
    credit_notes = relationship(
        "CreditNote", back_populates="invoice", cascade="all, delete-orphan", order_by="CreditNote.id"
    )

class InvoiceHistory(Base):
    """
    One money change, as the database saw it.

    Rows are written by triggers on invoices, invoice_items and payments, not by
    the application, so a change cannot be made without one. Nothing updates or
    deletes them: a trigger on this table refuses both.
    """

    __tablename__ = "invoice_history"

    id = Column(BigInteger, primary_key=True)
    tenant_id = Column(Integer, nullable=False)
    invoice_id = Column(Integer, nullable=False)
    # invoice, invoice_item or payment
    entity = Column(String(16), nullable=False)
    entity_id = Column(Integer, nullable=True)
    # created, updated or deleted
    action = Column(String(16), nullable=False)
    changed_by = Column(Integer, nullable=True)
    changed_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    before = Column(JSONB, nullable=True)
    after = Column(JSONB, nullable=True)

    __table_args__ = (
        Index(
            "ix_invoice_history_invoice",
            "tenant_id",
            "invoice_id",
            text("changed_at DESC"),
        ),
    )


class InvoiceItem(Base):
    __tablename__ = "invoice_items"

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=False, index=True)
    #: The tenant, carried on the line itself: the row holds amounts and a price,
    #: so it is customer data in its own right rather than a detail of its parent.
    tenant_id = Column(Integer, nullable=False, index=True)
    
    description = Column(String, nullable=False)
    # A line can be 2.5 hours or 1.25 kg. Integer quantities could not say so,
    # and GST asks for the quantity and the unit on the document.
    quantity = Column(Numeric(12, 3), default=1)
    unit_price = Column(Numeric(10, 2), nullable=False)

    # ------------------------------------------------------------------
    # Tax on the line. The rate is basis points (18% is 1800) so it is an
    # integer and never a float: test_money_units walks every amount column
    # and fails on one, and a rate stored as 0.18 is a rate that rounds.
    # ------------------------------------------------------------------
    hsn_sac = Column(String(8), nullable=True)
    unit = Column(String(16), nullable=True)
    taxable_value = Column(Numeric(12, 2), nullable=True)
    tax_rate_bp = Column(Integer, nullable=True)
    cgst_amount = Column(Numeric(12, 2), nullable=True)
    sgst_amount = Column(Numeric(12, 2), nullable=True)
    igst_amount = Column(Numeric(12, 2), nullable=True)

    #: The book item this line was priced from, when it names one. SET NULL, so a
    #: removed item leaves the line reading as what it was priced at.
    price_book_item_id = Column(
        Integer, ForeignKey("price_book_items.id", ondelete="SET NULL"), nullable=True
    )

    invoice = relationship("Invoice", back_populates="items")

class CreditNote(Base):
    """
    A document that takes money off an invoice that has already been issued.

    The product had two ways to change what a customer owes and neither is this
    one: void the whole invoice, which erases the charge, or record a payment,
    which reduces the balance by saying money arrived. Neither can say "this
    customer owes 400 less than the invoice says, and here is why", which is
    what a credit note is for - a return, a price correction, a goodwill
    adjustment.

    It is its own document, so it carries its own number and the invoice's
    currency: a credit note is denominated in the document it credits, not in
    whatever the workspace's currency is today.
    """

    __tablename__ = "credit_notes"
    __table_args__ = (
        Index("ix_credit_notes_tenant_invoice", "tenant_id", "invoice_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=False, index=True)
    #: CN-<invoice number>/<n>, built where the note is written.
    number = Column(String(64), nullable=False)
    amount = Column(Numeric(10, 2), nullable=False)
    currency = Column(String(3), nullable=False)
    reason = Column(String(200), nullable=False)
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    invoice = relationship("Invoice", back_populates="credit_notes")


class Payment(Base):
    __tablename__ = "payments"

    # A provider reference is one payment. Two rows with the same reference in
    # one workspace are the same money counted twice, so the second delivery of
    # a retried payment is refused by the database even if the service check is
    # raced past. Rows without a reference are unaffected.
    __table_args__ = (
        Index(
            "uq_payment_tenant_reference",
            "tenant_id",
            "reference_id",
            unique=True,
            postgresql_where=text("reference_id IS NOT NULL"),
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=False, index=True)
    
    amount = Column(Numeric(10, 2), nullable=False)
    method = Column(String, default="bank_transfer") # stripe, cash, bank_transfer
    reference_id = Column(String, nullable=True) # External Transaction ID
    
    payment_date = Column(DateTime(timezone=True), server_default=func.now())
    
    invoice = relationship("Invoice", back_populates="payments")

class LedgerEntry(Base):
    """
    Double-entry bookkeeping log. Immutable audit trail of money movement.
    """
    __tablename__ = "ledger_entries"
    # The tax summary reads one workspace, one account, one period.
    __table_args__ = (
        Index("ix_ledger_tenant_account_created", "tenant_id", "account", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    
    transaction_type = Column(String, nullable=False) # credit, debit
    amount = Column(Numeric(10, 2), nullable=False)
    description = Column(String, nullable=False)
    
    # Link to source entity (Polymorphic-style association can be done via ID + Type)
    reference_entity = Column(String, nullable=True) # e.g. "Invoice"
    reference_id = Column(Integer, nullable=True)

    # What the money is owed to or by. A credit and a debit of the same amount
    # are not the same fact: an invoice credits revenue and credits tax payable,
    # and only the second is money owed to the government. Rows written before
    # this column existed have no account and are left NULL rather than guessed
    # at; the tax summary reads only rows that have one.
    account = Column(String(16), nullable=True)  # receivable, revenue, tax_payable
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())