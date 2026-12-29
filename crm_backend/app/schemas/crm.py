"""
Module: CRM Schemas
Context: Pod B - Data Validation Layer

Defines Pydantic models for Contact, Lead, and Deal operations.
Ensures strict typing and validation for API requests and responses.
"""

from pydantic import BaseModel, ConfigDict, EmailStr, Field, computed_field, field_validator, model_validator
from typing import Dict, Any, List, Optional, Literal
from datetime import date, datetime
from enum import Enum
import re


def _reachable(phone: Optional[str]) -> bool:
    """Whether a WhatsApp message can reach this number.

    The rule is ``phones.mobile_phone`` - the same function the send door uses -
    so the screen and the door cannot come to different conclusions about one
    number. A contact keeps the number the customer gave, landline or not: the
    record exists, and what must not happen is a send box that offers to message
    a landline and lets Meta be the one to say no.
    """
    from app.core.phones import PhoneRefused, mobile_phone

    if not phone:
        return False
    try:
        mobile_phone(phone)
    except PhoneRefused:
        return False
    return True


# --- Contact Schemas ---

class ContactBase(BaseModel):
    """
    Shared properties for Contact creation and updates.
    """
    # No constraints on the base: it is also the response model, and a response
    # schema has to describe what the database may hold. One contact row with an
    # empty name, a malformed email or a bad GSTIN answered 500 for the whole
    # workspace's list, one field at a time, because the form's rules were
    # enforced on the way out. The rules live on ContactCreate and ContactUpdate.
    name: str = Field(..., description="Full name of the contact")
    email: Optional[str] = Field(None, description="Email address")
    phone: Optional[str] = Field(None, description="E.164 formatted phone number")
    custom_fields: Optional[Dict[str, Any]] = Field(
        default_factory=dict,
        max_length=10,
        description="Arbitrary JSON data for custom attributes (e.g., source, preferences)"
    )

    # The customer's tax details. Exposed here because they are what a GST
    # invoice prints, and because a value that never reaches the API can never
    # be validated at entry.
    gstin: Optional[str] = Field(None, description="15-character GSTIN, validated on entry")
    billing_state_code: Optional[str] = Field(None, max_length=2, description="GST state code of the billing address")
    billing_address: Optional[str] = Field(None, description="Billing address as it prints on an invoice")
    shipping_state_code: Optional[str] = Field(None, max_length=2, description="GST state code of the delivery address")
    shipping_address: Optional[str] = Field(None, description="Delivery address, which decides the place of supply for goods")

class ContactCreate(ContactBase):
    """
    Payload for creating a new Contact: the fields, and every rule the form has.
    """

    name: str = Field(..., min_length=1, description="Full name of the contact")
    email: Optional[EmailStr] = Field(None, description="Email address")

    @field_validator('gstin')
    @classmethod
    def validate_gstin_shape(cls, v):
        """Refuse a GSTIN that cannot be one, before it reaches a tax invoice."""
        from app.services.gst import validate_gstin as _validate

        return _validate(v)

    @model_validator(mode="after")
    def validate_gstin_state(self):
        """
        The prefix and the address state have to agree.

        A model validator rather than a field one, because a field validator
        cannot see a sibling declared after it, and the state is declared below
        the GSTIN.
        """
        from app.services.gst import validate_gstin as _validate

        state = self.billing_state_code or self.shipping_state_code
        if self.gstin and state:
            _validate(self.gstin, state)
        return self

    @field_validator('phone')
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        """
        Store the canonical number, or refuse with what to type instead.

        This used to check the shape of what was typed and store it as typed, so
        "9811111111" was accepted and stored bare while the conversation for the
        same person held "+919811111111" - two records for one customer, and only
        one of them found by anything that matched on the number. The check is on
        the canonical result now: if it cannot be resolved to one number, the
        contact is not created with a number nothing can match.

        The rule lives here and on ContactUpdate, not on ContactBase: a response
        model that re-validated what is already stored would turn one row written
        before this rule into a 500 on the contacts list, which is a worse
        failure than the bad value itself.
        """
        if v is None:
            return v
        from app.core.phones import PhoneRefused, canonical_phone

        try:
            return canonical_phone(v)
        except PhoneRefused as refused:
            raise ValueError(str(refused))

class ContactUpdate(BaseModel):
    """
    Payload for patching a Contact (Partial Update).
    All fields are optional.
    """
    # A field this schema does not model is refused rather than dropped:
    # PATCH {"status": "done"} used to answer 200 and change nothing.
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(None, min_length=1)
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    custom_fields: Optional[Dict[str, Any]] = None
    gstin: Optional[str] = None
    billing_state_code: Optional[str] = Field(None, max_length=2)
    billing_address: Optional[str] = None
    shipping_state_code: Optional[str] = Field(None, max_length=2)
    shipping_address: Optional[str] = None

    @field_validator('gstin')
    @classmethod
    def validate_gstin_shape(cls, v):
        """The GSTIN's shape, checked by the one validator the invoice path uses too."""
        from app.services.gst import validate_gstin as _validate

        return _validate(v)

    @model_validator(mode="after")
    def validate_gstin_state(self):
        """The GSTIN's prefix and the contact's state have to agree."""
        from app.services.gst import validate_gstin as _validate

        state = self.billing_state_code or self.shipping_state_code
        if self.gstin and state:
            _validate(self.gstin, state)
        return self
    
    @field_validator('phone')
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        """The same rule as create: canonical, or refused with a reason."""
        if v is None:
            return v
        from app.core.phones import PhoneRefused, canonical_phone

        try:
            return canonical_phone(v)
        except PhoneRefused as refused:
            raise ValueError(str(refused))

class ContactOut(ContactBase):
    """
    Response model for Contact details.
    Includes system-generated fields.
    """
    id: int
    tenant_id: Optional[int] = None # Optional because legacy contacts might lack it
    # Null when the person who entered it has left: the contact belongs to the
    # business and stays, unowned, rather than being deleted with them.
    owner_id: Optional[int] = None
    created_at: datetime
    # Where the record came from. None on rows that predate the column.
    source: Optional[str] = None
    #: Set only when the id that was asked for had been merged into this record:
    #: the id the client used. The screen says "merged into this record" rather
    #: than quietly showing a different person.
    merged_from_id: Optional[int] = None

    # Pydantic V2 config for ORM compatibility
    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[misc]
    @property
    def whatsapp_reachable(self) -> bool:
        """Whether a WhatsApp message can reach the number on this row."""
        return _reachable(self.phone)


# --- Lead Schemas ---

class LeadStatus(str, Enum):
    """Strict typing for lead pipeline stages."""
    new = "new"
    contacted = "contacted"
    qualified = "qualified"
    converted = "converted"

class LeadCreate(BaseModel):
    """Payload for creating a new Lead."""
    name: str = Field(..., min_length=2, description="Full name of the lead")
    email: Optional[EmailStr] = Field(None, description="Contact email")
    phone: Optional[str] = Field(None, description="E.164 formatted phone number")
    contact_id: Optional[int] = Field(
        None, description="The contact this lead is, chosen from this workspace"
    )
    #: Which line of the uploaded file this row came from, when the client knows.
    #: Kept so a dispute about one row can point at the file rather than the batch.
    source_line: Optional[int] = Field(None, ge=1)

    @field_validator('phone')
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        """The canonical number, or a sentence saying what to type instead.

        This used to strip spaces and store whatever digits were left, so a
        lead typed as 9811111111 was held bare while the contact and the
        conversation for the same person held +919811111111: three records for
        one customer and a match that found only some of them.
        """
        if v is None:
            return v
        from app.core.phones import PhoneRefused, canonical_phone

        try:
            return canonical_phone(v)
        except PhoneRefused as refused:
            raise ValueError(str(refused))

class LeadUpdate(BaseModel):
    """
    Payload for updating a Lead (Partial Update).
    All fields are optional.
    
    SECURITY: Converted leads cannot be updated (enforced in service layer).
    """
    # A field this schema does not model is refused rather than dropped:
    # PATCH {"status": "done"} used to answer 200 and change nothing.
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(None, min_length=2, description="Full name of the lead")
    email: Optional[EmailStr] = Field(None, description="Contact email")
    phone: Optional[str] = Field(None, description="E.164 formatted phone number")
    status: Optional[LeadStatus] = Field(None, description="Update the current pipeline stage")
    owner_id: Optional[int] = Field(None, description="Reassign lead owner")
    contact_id: Optional[int] = Field(None, description="The contact this lead is")

    @field_validator('phone')
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        """The same rule as create: canonical, or refused with a reason."""
        if v is None:
            return v
        from app.core.phones import PhoneRefused, canonical_phone

        try:
            return canonical_phone(v)
        except PhoneRefused as refused:
            raise ValueError(str(refused))

class LeadOut(BaseModel):
    """Response model for Lead details.

    ``email`` is a plain string here for the same reason as on ContactOut: a row
    imported or written before the form's rule must not break the list.
    """
    id: int
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    status: LeadStatus
    created_at: datetime
    tenant_id: int
    # Null when the owner left the workspace; the lead stays and shows as unowned.
    owner_id: Optional[int] = None
    # The contact this lead is, when someone said so. Null means nobody has
    # said; the screen says that in words rather than showing a blank.
    contact_id: Optional[int] = None
    contact_name: Optional[str] = None
    expected_close_date: Optional[date] = None
    #: When it actually closed, won or lost. Null while it is open, and on a deal
    #: that closed before this was recorded and whose trail had no close row.
    #: A target counts what closed inside its period, so this is the date that
    #: answers "did we hit the number".
    closed_at: Optional[datetime] = None
    #: The stored number. A screen that shows a forecast shows this, not a guess
    #: from the stage: one number for one deal.
    probability: Optional[int] = None
    lost_reason: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[misc]
    @property
    def whatsapp_reachable(self) -> bool:
        """Whether a WhatsApp message can reach the number on this row."""
        return _reachable(self.phone)


# --- Bulk Ops Schemas ---

class BulkLeadCreate(BaseModel):
    leads: List[LeadCreate] = Field(..., min_length=1)

    #: Where the list came from and on what basis these people may be messaged.
    #: Required, with no "unknown": an import that cannot say is refused, because
    #: a list whose origin nobody can name is the one that gets a number
    #: restricted, and the receipt has to be written when the rows are.
    consent_basis: Literal["customer_provided", "existing_relationship", "shared_list"] = Field(
        ..., description="Why these people may be contacted"
    )
    source_file: Optional[str] = Field(
        None, max_length=255, description="The file these rows were read from"
    )

class BulkLeadDelete(BaseModel):
    lead_ids: List[int] = Field(..., min_length=1)

class BulkLeadUpdate(BaseModel):
    # A field this schema does not model is refused rather than dropped:
    # PATCH {"status": "done"} used to answer 200 and change nothing.
    model_config = ConfigDict(extra="forbid")

    lead_ids: List[int] = Field(..., min_length=1)
    updates: Dict[str, Any]


# --- Deal Schemas ---

class PromoteRequest(BaseModel):
    """
    Payload for promoting a Lead to a Deal.
    Requires value in cents to prevent floating-point errors (e.g., $100.00 = 10000).
    """
    value_cents: int = Field(..., gt=0, description="Deal value in cents")
    seller_id: Optional[int] = Field(None, description="ID of the user assigned to this deal")

# The stages are rows now, one set per workspace (app/models/crm.py DealStage, and
# app/services/deal_stages.py to read them). There is deliberately no tuple here: a
# list in the schema was one of four spellings of the same fact, and the fourth was
# a CHECK constraint in the database that no workspace could change.


class DealCreate(BaseModel):
    """
    A deal someone opens by hand, rather than by converting a lead.

    It belongs to a lead or to a contact: exactly one of the two, because a
    second link would let the two disagree about who the customer is.
    """

    lead_id: Optional[int] = Field(default=None, description="The lead this deal came from")
    contact_id: Optional[int] = Field(
        default=None, description="The customer, when there is no lead behind the deal"
    )
    value_cents: int = Field(default=0, ge=0, description="Deal value in cents")
    #: Which of this workspace's stages the deal starts in. Omitted means the first
    #: stage on its board, which is what "new" used to mean for everybody.
    stage_id: Optional[int] = Field(default=None)
    #: The same stage, named instead of numbered, for a caller that does not hold
    #: ids: an import file, a script, a client written before the board existed.
    #: Both the id and the name is an error rather than a guess at which one wins.
    stage: Optional[str] = Field(
        default=None,
        max_length=60,
        description="The stage by name, when you do not have its id. Not both.",
    )
    seller_id: Optional[int] = Field(default=None, description="Defaults to you")
    expected_close_date: Optional[date] = Field(
        default=None, description="When it is expected to close, if anyone knows"
    )
    probability: Optional[int] = Field(
        default=None,
        ge=0,
        le=100,
        description="0-100. Defaults from the stage at creation, then it is the row's own number",
    )

    @model_validator(mode="after")
    def _one_owner(self):
        if (self.lead_id is None) == (self.contact_id is None):
            raise ValueError(
                "A deal belongs to a lead or to a contact, and to exactly one of them."
            )
        return self


class DealUpdate(BaseModel):
    """Any subset of the writable fields. Omitted means unchanged."""
    # A field this schema does not model is refused rather than dropped:
    # PATCH {"status": "done"} used to answer 200 and change nothing.
    model_config = ConfigDict(extra="forbid")

    value_cents: Optional[int] = Field(default=None, ge=0)
    stage_id: Optional[int] = None
    #: The stage by name, for a caller without ids. Not both; see DealCreate.
    stage: Optional[str] = Field(default=None, max_length=60)
    seller_id: Optional[int] = None
    expected_close_date: Optional[date] = None
    #: Set by hand when a rep knows better than the stage. The stored number is
    #: what the forecast reads, so this is the only way it changes.
    probability: Optional[int] = Field(default=None, ge=0, le=100)
    lost_reason: Optional[str] = Field(default=None, max_length=200)


class DealClose(BaseModel):
    """
    How a deal ended. Won or lost, and nothing else: an open stage here would be
    a move wearing a close's clothes.
    """

    model_config = ConfigDict(extra="forbid")

    #: How it ended. Not a stage: a workspace names its own stages, but a deal that
    #: ended ended, and the service moves it to that workspace's won or lost stage.
    outcome: Literal["won", "lost"] = "won"
    #: Why it was lost. Required when the outcome is lost, refused as empty
    #: rather than defaulted to a blank: a lost deal with no reason teaches
    #: nobody anything, and the prompt is the only moment the rep knows it.
    lost_reason: Optional[str] = Field(default=None, max_length=200)

    @field_validator("outcome")
    @classmethod
    def _is_closed(cls, value: str) -> str:
        if value not in ("won", "lost"):
            raise ValueError("outcome must be won or lost")
        return value

    @model_validator(mode="after")
    def _a_loss_says_why(self):
        if self.outcome == "lost" and not (self.lost_reason or "").strip():
            raise ValueError("Say why the deal was lost - one line is enough.")
        return self


class DealReopen(BaseModel):
    """
    Where a closed deal goes back to.

    Only an open stage: reopening means leaving won or lost, and a request that
    names one of those is asking to stay closed. Omitted means the stage the
    deal was in before it closed, which the close wrote down in the trail.
    """

    #: Which open stage to put it back in. Omitted means the stage it was in before
    #: it closed, which the close wrote down in the trail. Whether the stage named
    #: here is open is a question about the workspace's own rows, so the service
    #: answers it rather than a validator that cannot see them.
    stage_id: Optional[int] = None
    #: The stage by name, for a caller without ids. Not both; see DealCreate.
    stage: Optional[str] = Field(default=None, max_length=60)


class DealOut(BaseModel):
    """Response model for Deal details."""
    id: int
    #: Null when the deal belongs to a customer directly - a repeat order with
    #: no lead behind it. A row always has one of the two; see deal_identity.
    lead_id: Optional[int] = None
    value_cents: int
    #: What that value is worth, in ISO 4217 letters, taken when the deal was
    #: written. A screen that printed the workspace's current currency instead
    #: read a deal from before a currency change in the wrong money.
    currency: str = "INR"
    stage_id: Optional[int] = None
    #: What this workspace calls that stage. The name is what a screen shows and what
    #: an export column holds; the id is what everything joins on.
    stage: Optional[str] = None
    seller_id: Optional[int] = None
    created_at: datetime
    tenant_id: int
    # Whose deal it is, in words. A row that prints an id tells nobody anything.
    lead_name: Optional[str] = None
    # The customer, read through the lead: the deal belongs to the lead, and the
    # lead knows which contact it is. A second link on the deal would allow the
    # two to disagree. Null when the lead names no contact.
    contact_id: Optional[int] = None
    contact_name: Optional[str] = None
    expected_close_date: Optional[date] = None
    #: The stored number, never a guess from the stage. One number for one deal.
    probability: Optional[int] = None
    lost_reason: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
class DealNoteIn(BaseModel):
    """A note someone types about one deal."""

    body: str = Field(..., min_length=1, max_length=5000)


class DealNoteOut(BaseModel):
    """One note about a deal, as the panel shows it."""

    id: int
    body: str
    occurred_at: datetime
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class DealAttachmentIn(BaseModel):
    """
    A file to put on a deal, by the id the upload already returned.

    The upload is POST /files and it stays the only way a file enters this
    product: the type is taken from the bytes there and the size is capped there.
    This names the result, so the safety story is written once.
    """

    file_id: int = Field(..., ge=1)


class DealAttachmentOut(BaseModel):
    """One file on a deal, enough for the panel to list and open it."""

    file_id: int
    filename: str
    mime_type: str
    byte_size: int
    created_at: datetime
