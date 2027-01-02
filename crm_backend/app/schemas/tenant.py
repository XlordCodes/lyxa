# app/schemas/tenant.py
"""
Module: Tenant Schemas
Context: Pod A - Identity & Multi-Tenancy

Pydantic models for Tenant read and write operations.

SECURITY NOTE:
  Raw credential values (resend_api_key, wa_access_token, etc.) are accepted
  on write operations but intentionally excluded from the standard TenantOut
  response model.  A future phase can return masked/redacted indicators
  (e.g. "re_****...abc1") instead of the raw key strings.
"""

import re

from pydantic import field_validator, BaseModel, ConfigDict, Field
from typing import Optional
from datetime import datetime


# ---------------------------------------------------------------------------
# Base / shared properties
# ---------------------------------------------------------------------------

class TenantBase(BaseModel):
    """Properties shared by create and read operations."""
    name: str = Field(..., min_length=1, description="Human-readable workspace name")


# ---------------------------------------------------------------------------
# Write schemas  (credentials are accepted here)
# ---------------------------------------------------------------------------

class TenantCreate(TenantBase):
    """Payload for provisioning a new tenant workspace."""
    pass


CURRENCY_CODE = re.compile(r"^[A-Z]{3}$")


class TenantUpdate(BaseModel):
    """
    Partial-update schema for a Tenant workspace.
    All fields are optional — only supplied fields are patched.
    """
    # A field this schema does not model is refused rather than dropped:
    # PATCH {"status": "done"} used to answer 200 and change nothing.
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(None, min_length=1)
    email_from_address: Optional[str] = Field(
        None,
        description="The address this workspace sends email from, verified in its own Resend account",
    )
    email_from_name: Optional[str] = Field(
        None,
        description="The display name recipients see on this workspace's email",
    )
    round_robin_leads: Optional[bool] = Field(
        None,
        description="Whether a new lead goes to the next person in the workspace",
    )
    timezone: Optional[str] = Field(
        None,
        max_length=64,
        description="IANA zone name this workspace's reports are grouped by, such as Asia/Kolkata",
    )
    lead_assignment_fallback_user_id: Optional[int] = Field(
        None,
        description=(
            "Who takes a lead when nobody in the round robin is available. "
            "Null means the workspace's first admin."
        ),
    )
    currency: Optional[str] = Field(
        None,
        description="ISO 4217 code, three letters, for amounts with no code of their own",
    )
    page_revisit_alerts: Optional[bool] = Field(
        None,
        description="Whether a customer coming back to the shop's own site rings a bell",
    )
    # The workspace's own tax identity. These are what every issued invoice
    # prints as the supplier, and what /finance/invoices/issue refuses to run
    # without. They stay editable after the first invoice: businesses move and
    # correct typos, and an invoice keeps the details it was issued under.
    legal_name: Optional[str] = Field(
        None, max_length=160, description="The registered name printed on every invoice"
    )
    gstin: Optional[str] = Field(None, max_length=15, description="The workspace's GSTIN")
    state_code: Optional[str] = Field(
        None, max_length=2, description="Two-digit GST state code of the supplier"
    )
    address_line1: Optional[str] = Field(None, max_length=200)
    address_line2: Optional[str] = Field(None, max_length=200)
    city: Optional[str] = Field(None, max_length=120)
    postal_code: Optional[str] = Field(None, max_length=10)
    message_retention_days: Optional[int] = Field(
        None,
        ge=1,
        le=3650,
        description=(
            "How long to keep WhatsApp messages, in days. Null keeps them forever. "
            "The nightly prune deletes messages older than this."
        ),
    )
    activity_retention_days: Optional[int] = Field(
        None,
        ge=1,
        le=3650,
        description=(
            "How long to keep captured activity (email, calendar, notes, calls), in days. "
            "Null keeps it forever. Measured from when the thing happened."
        ),
    )
    ai_context_ttl_hours: Optional[int] = Field(
        None,
        ge=1,
        le=8760,
        description=(
            "How long the assistant may refer back to earlier questions in a "
            "conversation, in hours, counted from the last question. Default 24."
        ),
    )

    @field_validator("currency")
    @classmethod
    def normalise_currency(cls, value: Optional[str]) -> Optional[str]:
        """
        Accept "inr" and store "INR". Refuse anything that is not three
        letters: a code the formatter cannot render turns every amount in the
        workspace into a broken string, and there is no sensible guess to make
        on the way back.
        """
        if value is None:
            return value
        code = value.strip().upper()
        if not CURRENCY_CODE.match(code):
            raise ValueError(
                "currency must be a three-letter ISO 4217 code, such as INR or USD"
            )
        return code


class TenantCredentialsUpdate(BaseModel):
    """
    Dedicated schema for updating BYON integration credentials.
    Kept separate from TenantUpdate so that a privileged 'settings' endpoint
    can accept credentials without mixing them into general workspace updates.
    """
    # A field this schema does not model is refused rather than dropped:
    # PATCH {"status": "done"} used to answer 200 and change nothing.
    model_config = ConfigDict(extra="forbid")

    resend_api_key: Optional[str] = Field(None, description="Resend API key for email delivery")
    wa_access_token: Optional[str] = Field(None, description="Meta WhatsApp Cloud API access token")
    wa_phone_number_id: Optional[str] = Field(None, description="Meta phone number ID (used for webhook routing)")
    wa_business_account_id: Optional[str] = Field(None, description="Meta WhatsApp Business Account ID")

    @field_validator(
        "resend_api_key",
        "wa_access_token",
        "wa_phone_number_id",
        "wa_business_account_id",
    )
    @classmethod
    def reject_blank(cls, value: Optional[str], info) -> Optional[str]:
        """
        A blank string is refused, not stored.

        The settings form sends every field it holds, so saving a Resend key
        also sent empty strings for the WhatsApp fields, and the endpoint wrote
        them over the stored credentials: the workspace's WhatsApp number and
        token disappeared because the form had nothing to put there.

        Omitted means "leave it alone". Blank is a client that has not
        distinguished the two, and refusing it is the only reading that cannot
        destroy a working integration.
        """
        if value is None:
            return value
        if not value.strip():
            raise ValueError(
                f"{info.field_name} cannot be blank. Omit the field to leave the "
                "stored value unchanged."
            )
        return value.strip()


# ---------------------------------------------------------------------------
# Read schemas  (credentials are NOT exposed)
# ---------------------------------------------------------------------------

class TenantOut(TenantBase):
    """
    Public response model for Tenant details.

    ``name`` is redeclared without the minimum length: a workspace whose name is
    empty is a workspace somebody has to be able to open in order to fix it.
    Raw credential strings are intentionally excluded.
    A boolean indicator shows whether each credential slot is configured,
    without revealing the key value itself.
    """
    name: str
    id: int
    created_at: datetime
    currency: str = Field("USD", description="Workspace currency, ISO 4217 letters")
    page_revisit_alerts: bool = Field(
        True, description="Whether a customer coming back to the shop's own site rings a bell"
    )
    round_robin_leads: bool = Field(
        True, description="Whether a new lead goes to the next person in the workspace"
    )
    timezone: str = Field(
        "Asia/Kolkata", description="IANA zone name this workspace's reports are grouped by"
    )
    lead_assignment_fallback_user_id: Optional[int] = Field(
        None,
        description="Who takes a lead when nobody in the round robin is available",
    )
    message_retention_days: Optional[int] = Field(
        None,
        description="Days of WhatsApp history this workspace keeps. Null means forever.",
    )
    activity_retention_days: Optional[int] = Field(
        None,
        description="Days of captured activity this workspace keeps. Null means forever.",
    )
    ai_context_ttl_hours: int = Field(
        24,
        description="Hours the assistant keeps referring back to a conversation, from its last question.",
    )
    email_from_address: Optional[str] = Field(
        None, description="The address this workspace sends email from, when it has its own Resend account"
    )
    email_from_name: Optional[str] = Field(
        None, description="The display name recipients see on this workspace's email"
    )
    sending_mode: Optional[str] = Field(
        None,
        description="'own_domain' when the workspace sends on its own verified address, 'platform' when it sends on the platform's sending subdomain",
    )

    # The supplier block a GST invoice has to print. Null until the workspace
    # starts issuing invoices, which is why none of it is required.
    legal_name: Optional[str] = None
    gstin: Optional[str] = None
    state_code: Optional[str] = None
    address_line1: Optional[str] = None
    address_line2: Optional[str] = None
    city: Optional[str] = None
    postal_code: Optional[str] = None
    invoice_series_prefix: Optional[str] = None

    # Presence indicators — True means the credential is set, False means empty.
    has_resend_key: bool = Field(False, description="Whether a Resend API key has been configured")
    has_wa_credentials: bool = Field(False, description="Whether WhatsApp credentials have been configured")

    model_config = ConfigDict(from_attributes=True)


class TenantOutFull(TenantBase):
    """
    INTERNAL / admin-only response that includes raw credential values.
    Must NOT be used on public API routes.
    """
    id: int
    created_at: datetime
    resend_api_key: Optional[str] = None
    wa_access_token: Optional[str] = None
    wa_phone_number_id: Optional[str] = None
    wa_business_account_id: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
