# app/schemas/finance.py
"""
Module: Finance Pydantic Schemas
Context: Pod B - Finance Domain.

Defines the data validation rules for Invoices, Payments, and Ledger entries.
Prioritizes decimal accuracy for monetary values.
"""

from typing import List, Optional
from datetime import date
from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, computed_field, field_validator
from app.core.money import sum_lines
from app.services.money import invoice_outstanding

# --- SHARED BASES ---

class InvoiceItemBase(BaseModel):
    # No minimum length here, and that is deliberate. This base is also the
    # response model, and a response schema must describe what the database is
    # allowed to hold, not what the form prefers: a line stored as "Q1" is legal
    # data, and a constraint here made GET /finance/invoices answer 500 for the
    # whole workspace the moment one such line existed. The rule that a person
    # must type something belongs on the input model below.
    description: str = Field(..., max_length=500, description="Line item description")
    # A line can be 2.5 hours, so this is a decimal and not an integer. The
    # column changed with the GST work; this is the same fact in the schema.
    quantity: Decimal = Field(default=Decimal("1"), gt=0, description="Quantity, must be positive")
    unit_price: Decimal = Field(..., gt=0, decimal_places=2, description="Price per unit")

class InvoiceDocumentIn(BaseModel):
    """
    The externally issued invoice attached to this record.

    ``issuer`` and ``number`` come off the document itself. There is no
    sequence here on purpose: a number this product made up would be the one
    number on the record that means nothing to a tax officer.
    """

    file_id: int = Field(..., description="An uploaded PDF in this workspace")
    issuer: str = Field(..., min_length=2, max_length=120)
    number: str = Field(..., min_length=1, max_length=64)
    document_date: date


class PaymentBase(BaseModel):
    amount: Decimal = Field(..., gt=0, decimal_places=2, description="Payment amount")
    method: str = Field(default="bank_transfer", description="e.g. stripe, cash, bank_transfer")
    reference_id: Optional[str] = Field(None, description="External transaction ID")

# --- INPUT MODELS (Create/Update) ---

class InvoiceItemCreate(InvoiceItemBase):
    """
    A line somebody types, on an invoice.

    One character is enough: "A", "Q1" and "2x" are things people write on a
    line, and invoice lines now obey the same rule quote lines always did. The
    two disagreed, and the conversion between them copied a short description
    into a row the invoice schema then refused to serialize.
    """

    description: str = Field(..., min_length=1, max_length=500, description="Line item description")

class InvoiceCreate(BaseModel):
    """
    Schema for creating a new Invoice.
    Includes nested items to allow atomic creation.
    
    SECURITY: Validates that invoice total is positive to prevent
    negative invoices or credit memos from being created via this endpoint.
    """
    contact_id: int = Field(..., description="ID of the CRM Contact")
    # Omitted means "the workspace's currency". It used to default to USD here,
    # which quietly issued a dollar invoice in a rupee workspace and made the
    # omission indistinguishable from a deliberate USD.
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    due_date: Optional[datetime] = None
    items: List[InvoiceItemCreate] = Field(..., min_length=1, description="At least one line item is required")

    @field_validator('currency')
    def uppercase_currency(cls, v):
        """Store the code in ISO 4217 case, so "inr" and "INR" are one currency."""
        return v.upper() if v else v
    
    @field_validator('items')
    def validate_positive_total(cls, v):
        """
        Ensure invoice total is positive.
        Prevents negative invoices or zero-value invoices.
        Credit memos should use a separate endpoint.
        """
        # The same sum the invoice will store, so the validator refuses exactly the
        # invoices the issuer would refuse.
        total = sum_lines(v)
        if total <= 0:
            raise ValueError(f'Invoice total must be positive. Calculated total: {total}')
        return v

class PaymentCreate(PaymentBase):
    """Schema for recording a payment against an invoice."""
    invoice_id: int

# --- OUTPUT MODELS (Responses) ---

class InvoiceItemResponse(InvoiceItemBase):
    id: int
    invoice_id: int

    # What the printed document needs, per line: the HSN or SAC code, the unit,
    # the taxable value and the tax, split the way Rule 46 asks for it.
    hsn_sac: Optional[str] = None
    unit: Optional[str] = None
    taxable_value: Optional[Decimal] = None
    tax_rate_bp: Optional[int] = None
    cgst_amount: Optional[Decimal] = None
    sgst_amount: Optional[Decimal] = None
    igst_amount: Optional[Decimal] = None
    
    # Allow SQLAlchemy models to be converted to Pydantic
    model_config = ConfigDict(from_attributes=True)

class PaymentResponse(PaymentBase):
    id: int
    invoice_id: int
    payment_date: datetime
    tenant_id: int

    model_config = ConfigDict(from_attributes=True)

class CreditNoteOut(BaseModel):
    """A credit note as a screen reads it: what it took off, and why."""

    id: int
    invoice_id: int
    number: str
    amount: Decimal
    #: The invoice's currency, copied when the note was written. A credit note is
    #: part of the document it credits, not of today's workspace setting.
    currency: str
    reason: str
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class CreditNoteIn(BaseModel):
    """What somebody asks for when they take money off an invoice."""

    amount: Decimal = Field(gt=0, description="How much to take off, in the invoice's currency")
    reason: str = Field(min_length=1, max_length=200)


class InvoiceResponse(BaseModel):
    """
    Full Invoice representation including calculated totals and nested items.
    """
    id: int
    tenant_id: int
    #: Null once the customer has been deleted: the invoice outlives them and
    #: keeps their name in recipient_name. A required int here made the response
    #: model reject the very row the migration allows, which answered 500 on a
    #: real invoice.
    contact_id: Optional[int] = None
    # Who the invoice is for. The list used to print the raw id, which is a
    # number nobody recognises. Falls back to null when the contact is gone.
    contact_name: Optional[str] = None
    # The number a send would go to, and what WhatsApp last said about it. The
    # send dialog needs both before it sends: a number known not to be on
    # WhatsApp is the one case where the invoice cannot arrive, and the person
    # sending should hear it before the button rather than after the failure.
    contact_phone: Optional[str] = None
    contact_whatsapp_state: Optional[str] = None
    
    total_amount: Decimal
    currency: str
    status: str
    due_date: Optional[datetime]
    created_at: datetime
    updated_at: Optional[datetime]

    # The outcome of the last invoice email, once the worker has run. Null means
    # nothing has been sent yet, which is different from "sent".
    last_email_status: Optional[str] = None
    last_email_error: Optional[str] = None
    last_emailed_at: Optional[datetime] = None
    
    # The invoice as the workspace's accounting tool issued it. Lyxa
    # carries the document; it does not issue one, so these say what the
    # document says rather than anything this product generated.
    document_file_id: Optional[int] = None
    document_issuer: Optional[str] = None
    document_number: Optional[str] = None
    document_date: Optional[date] = None

    # The invoice as Lyxa issued it. Null on an imported one, which is how
    # a caller tells the two apart without asking which endpoint made it.
    invoice_number: Optional[str] = None
    financial_year: Optional[str] = None
    issued_at: Optional[datetime] = None
    place_of_supply_state_code: Optional[str] = None
    place_of_supply_state_name: Optional[str] = None
    tax_treatment: Optional[str] = None
    reverse_charge: bool = False
    subtotal: Optional[Decimal] = None
    tax_total: Optional[Decimal] = None
    # The supplier as the document was issued under, copied onto the invoice at
    # issue time. A printed tax invoice has to keep saying what it said when it
    # was issued: correcting the workspace address must not rewrite a document a
    # customer already holds. The live workspace identity is only a fallback for
    # a row that has no snapshot.
    issuer_name: Optional[str] = None
    issuer_gstin: Optional[str] = None
    issuer_state_code: Optional[str] = None
    issuer_address: Optional[str] = None

    recipient_name: Optional[str] = None
    recipient_gstin: Optional[str] = None
    recipient_state_code: Optional[str] = None
    recipient_address: Optional[str] = None
    delivery_state_code: Optional[str] = None
    delivery_address: Optional[str] = None
    cancelled_at: Optional[datetime] = None
    void_reason: Optional[str] = None

    # Nested relations
    items: List[InvoiceItemResponse] = []
    payments: List[PaymentResponse] = []
    credit_notes: List[CreditNoteOut] = []

    model_config = ConfigDict(from_attributes=True)

    # Computed here, not in the client: two places doing this arithmetic will
    # eventually disagree, and the disagreement would be about money.
    @computed_field  # type: ignore[prop-decorator]
    @property
    def amount_paid(self) -> Decimal:
        """What has been paid against the invoice, summed from its payments."""
        total = Decimal("0")
        for payment in self.payments:
            total += Decimal(str(payment.amount))
        return total

    @computed_field  # type: ignore[prop-decorator]
    @property
    def amount_credited(self) -> Decimal:
        """What credit notes have taken off the invoice."""
        total = Decimal("0")
        for note in self.credit_notes:
            total += Decimal(str(note.amount))
        return total

    @computed_field  # type: ignore[prop-decorator]
    @property
    def balance(self) -> Decimal:
        """What is still owed: the total, less what was paid, less what was credited.

        This used to subtract only the payments, so a credit note would have been
        a document that changed nothing anybody could see. The arithmetic itself
        lives in app/services/money.py so the payment check and this answer
        cannot drift apart.
        """
        return invoice_outstanding(self)

class InvoiceSummaryResponse(BaseModel):
    """
    An invoice as a read-only role sees it: what it is and where it stands.

    A viewer is read-only, and read-only does not include money. The amounts,
    the tax split, the customer's GSTIN and the payment history are all left out
    rather than blanked, so the shape itself says what this role may read - a
    column added to InvoiceResponse later cannot appear here by accident.

    Everything that says which document this is stays: the number, the status,
    the due date, who it is for. That is what a salesperson needs to answer
    "has this been invoiced yet" without seeing what it is worth.
    """

    id: int
    tenant_id: int
    #: Null once the customer has been deleted, the same as InvoiceResponse.
    contact_id: Optional[int] = None
    contact_name: Optional[str] = None

    currency: str
    status: str
    due_date: Optional[datetime]
    created_at: datetime
    updated_at: Optional[datetime]

    last_email_status: Optional[str] = None
    last_emailed_at: Optional[datetime] = None

    document_file_id: Optional[int] = None
    document_issuer: Optional[str] = None
    document_number: Optional[str] = None
    document_date: Optional[date] = None

    invoice_number: Optional[str] = None
    financial_year: Optional[str] = None
    issued_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    void_reason: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


def invoice_view(role_name: Optional[str], invoice):
    """The invoice as this role may read it."""
    from app.core.roles import ROLE_VIEWER

    if role_name == ROLE_VIEWER:
        return InvoiceSummaryResponse.model_validate(invoice, from_attributes=True)
    return InvoiceResponse.model_validate(invoice, from_attributes=True)


class LedgerEntryResponse(BaseModel):
    id: int
    transaction_type: str
    amount: Decimal
    description: str
    reference_entity: Optional[str]
    reference_id: Optional[int]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class InvoiceDocumentSendIn(BaseModel):
    """
    Send the attached invoice document to a customer over WhatsApp.

    Without ``to_number`` the invoice's own customer is the recipient, which is
    the normal case: the document goes to the person it is addressed to. A
    number can be given for the cases where it is not - a customer who asked for
    it on a second number - and it still has to pass consent and the window.
    """

    to_number: Optional[str] = Field(None, max_length=32)
    caption: Optional[str] = Field(None, max_length=512)


class InvoiceDocumentSent(BaseModel):
    """What happened, in terms the sender can check in the conversation."""

    status: str
    message_id: int
    provider_message_id: Optional[str] = None
    to_number: str
    # None when the PDF was rendered from an invoice this workspace issued: there
    # is no stored file behind it.
    file_id: Optional[int] = None
    filename: str
    caption: Optional[str] = None


class IssueLineIn(BaseModel):
    """One line of an invoice Lyxa issues itself."""

    # Three characters, matching what the response model requires and what the
    # printed document needs. At one character the request was accepted, the
    # invoice was issued and committed, and then serialising the answer failed:
    # a 500 for the caller with a real invoice in the books.
    description: str = Field(..., min_length=3, max_length=200)
    quantity: Decimal = Field(..., gt=0)
    unit_price: Decimal = Field(..., ge=0)
    #: Optional when the line names a price book item: the book carries the code
    #: and the unit, and typing them again is how the two disagree. The route
    #: refuses a line that has neither.
    hsn_sac: Optional[str] = Field(
        None, min_length=4, max_length=8, description="HSN for goods, SAC for services"
    )
    unit: Optional[str] = Field(None, min_length=1, max_length=16)
    tax_rate_bp: int = Field(..., ge=0, le=2800, description="Rate in basis points: 18% is 1800")
    #: When the line names something in the price book, the book's price is the
    #: price. A line that disagrees is refused rather than quietly re-priced.
    price_book_item_id: Optional[int] = None

    @field_validator("hsn_sac")
    @classmethod
    def _digits(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        digits = value.strip()
        if not digits.isdigit():
            raise ValueError("HSN and SAC codes are digits.")
        return digits


class InvoiceCustomerIn(BaseModel):
    """The customer an invoice is moved to.

    Reassigning is how the delete refusal's instruction - "reassign them" - is
    actually carried out, so it has to exist as an action of its own.
    """

    model_config = ConfigDict(extra="forbid")

    contact_id: int


class InvoiceIssueIn(BaseModel):
    """What it takes to issue an invoice: who it is for, and what is on it."""

    contact_id: int
    items: List[IssueLineIn] = Field(..., min_length=1)
    #: When the money is due. Optional, because an invoice issued without one is
    #: still an invoice - but the routes that do receive one now keep it.
    due_date: Optional[datetime] = None


class IssueDraftLineIn(BaseModel):
    """The Rule 46 details one draft line needs before it can be issued."""

    item_id: int
    hsn_sac: str = Field(..., min_length=4, max_length=8, description="HSN for goods, SAC for services")
    unit: str = Field(..., min_length=1, max_length=16)
    tax_rate_bp: int = Field(..., ge=0, le=2800, description="Rate in basis points: 18% is 1800")


class InvoiceIssueDraftIn(BaseModel):
    """
    What issuing an existing draft needs on top of the draft itself.

    The description, quantity and price are the draft's own: they are what was
    agreed with the customer. These are the tax details the draft form does not
    ask for, and Rule 46 will not print a line without them.
    """

    items: List[IssueDraftLineIn] = Field(..., min_length=1)
    due_date: Optional[datetime] = None


class GstRateRow(BaseModel):
    """One rate and what was charged at it."""

    tax_rate_bp: int
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    tax: Decimal


class GstSummaryOut(BaseModel):
    """Output tax for a period, which is what a return is filled from."""

    from_date: datetime
    to_date: datetime
    invoice_count: int
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    tax_total: Decimal
    by_rate: List[GstRateRow]


class GstSupplierOut(BaseModel):
    """
    The supplier block a printed invoice carries.

    Readable by any member because a print view is not an administrative act,
    and because the alternative - the tenant endpoint - is admin-only and also
    returns credential presence flags that a document has no use for.
    """

    legal_name: Optional[str] = None
    gstin: Optional[str] = None
    state_code: Optional[str] = None
    address_line1: Optional[str] = None
    address_line2: Optional[str] = None
    city: Optional[str] = None
    postal_code: Optional[str] = None


class InvoiceVoidIn(BaseModel):
    """Why an invoice is being voided. Required: a voided number needs a reason."""

    reason: str = Field(..., min_length=3, max_length=200)


class InvoiceEmailIn(BaseModel):
    """Where to send an issued invoice. Defaults to the contact's address."""

    to_email: Optional[EmailStr] = None


class InvoiceEmailedOut(BaseModel):
    """What the send says happened: the address, not a claim about delivery."""

    sent_to: str
