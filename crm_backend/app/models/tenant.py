# app/models/tenant.py
"""
Module: Tenant (Workspace) Model
Context: Pod A - Identity & Multi-Tenancy

Defines the Tenant entity representing a SaaS workspace.
Each registration provisions a new Tenant and binds the first user as admin.

BYON (Bring Your Own Number): credential fields allow each tenant to supply
their own Resend and WhatsApp Cloud API keys so all outbound traffic originates
from that tenant's own registered phone number / sender domain, and their own
payments provider keys (Razorpay) so money is taken in the workspace's account
rather than the platform's.
"""

from sqlalchemy import Boolean, Column, DateTime, Integer, String, func, text
from sqlalchemy.orm import relationship
from app.core.security import decrypt_value, encrypt_value
from app.database import Base


class Tenant(Base):
    """
    Represents a SaaS workspace (organization/company).
    All data is scoped to a tenant via the tenant_id foreign key on other models.
    """
    __tablename__ = "tenants"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # -------------------------------------------------------------------------
    # Currency
    # The workspace's own money, in ISO 4217 letters, set in Settings.
    #
    # It is the fallback for every amount the workspace shows: deals and
    # inventory carry no code of their own, so they read this one. An invoice
    # carries its own code and that code wins, because an invoice is a document
    # a customer keeps and its currency is part of the document.
    #
    # NOT NULL with a server default, so no row is ever in the ambiguous state
    # of "an amount with no currency". Existing workspaces were backfilled to
    # USD by the migration, which is what their stored amounts were already
    # being displayed in.
    # -------------------------------------------------------------------------
    # Rupees by default: this product issues rupee invoices, and a workspace
    # that starts on another currency cannot issue one until somebody changes
    # it. A signup may name its own currency; this is what it gets otherwise.
    currency = Column(String(3), nullable=False, default="INR", server_default="INR")

    #: The plan this workspace is on. What each plan allows - seats, the AI
    #: ceiling - lives in app/services/plans.py, so a limit is written once.
    #: A workspace is never without one: the migration backfilled everybody to
    #: the starter plan, which is what they were effectively getting anyway.
    plan = Column(String(20), nullable=False, server_default="starter")

    #: Whether a new lead goes to the next person in the workspace rather than to
    #: whoever created it. On by default: an enquiry from a form or a forwarded
    #: email should not land on one desk and stay there. A workspace that wants
    #: leads to stay with their creator turns it off in Settings.
    #: The clock this workspace's reports are grouped by: an IANA zone name, not
    #: an offset, because an offset cannot answer "when did this month start"
    #: for a place that moves its clocks twice a year.
    #:
    #: Asia/Kolkata by default, on the same reasoning as the currency below: a
    #: signup may name its own, and this is what it gets otherwise. Every
    #: workspace this product launches with is an Indian shop, and a UTC default
    #: would put each of them five and a half hours out at every month boundary
    #: without ever saying so. A signup that names a country or a locale should
    #: have its zone derived from that here; today the signup path names neither,
    #: so this column is the only source.
    timezone = Column(String(64), nullable=False, default="Asia/Kolkata", server_default="Asia/Kolkata")

    round_robin_leads = Column(Boolean, nullable=False, server_default=text("true"))
    #: The person picked last, so the next choice is the one after them. A person
    #: rather than a position: a position means somebody else the moment the team
    #: changes, and this has to keep rotating honestly as people join and leave.
    round_robin_last_user_id = Column(Integer, nullable=True)
    #: Who takes a lead when the rotation cannot pick one - nobody in the pool is
    #: Available. Defaulted to the workspace owner when it is first needed, and
    #: skipped if they are Away too: a lead parked on somebody who cannot act on
    #: it is worse than a lead that says nobody has it.
    lead_assignment_fallback_user_id = Column(Integer, nullable=True)

    #: When this workspace was suspended, and why. Null means it is open.
    #:
    #: Suspension is the console's action, not a workspace's own setting: it is
    #: written only by the owner routes, and it is what ``get_current_user``
    #: reads to refuse every request from the people inside it. Nothing about the
    #: workspace's rows changes - a suspended workspace is closed, not emptied -
    #: so reinstating it is clearing these two columns and nothing else.
    suspended_at = Column(DateTime(timezone=True), nullable=True)
    suspended_reason = Column(String(200), nullable=True)

    @property
    def is_suspended(self) -> bool:
        """Whether this workspace is closed. Null is open, and is every default."""
        return self.suspended_at is not None

    #: Whether the daily sweep may chase this workspace's unpaid invoices.
    #: Off until somebody turns it on: a deployment must not start emailing a
    #: workspace's customers because a feature shipped.
    dunning_enabled = Column(Boolean, nullable=False, server_default=text("false"))

    #: Whether a customer coming back to the shop's own site rings a bell. On by
    #: default, because it is the reason the page-view evidence exists; a
    #: workspace that finds it noisy turns it off without losing the evidence.
    page_revisit_alerts = Column(Boolean, nullable=False, server_default=text("true"))

    # -------------------------------------------------------------------------
    # Tax identity (GST). Null until a workspace starts issuing invoices.
    #
    # These are the supplier's own details, and every document that is issued
    # quotes them. Once the first invoice exists they are frozen: a GSTIN or a
    # state that changes afterwards would make documents already in a buyer's
    # hands disagree with the register. The service refuses the change; the
    # first_invoice_issued_at column is what it reads to know the freeze is on.
    # -------------------------------------------------------------------------
    legal_name = Column(String(160), nullable=True)
    gstin = Column(String(15), nullable=True)
    state_code = Column(String(2), nullable=True)
    address_line1 = Column(String(160), nullable=True)
    address_line2 = Column(String(160), nullable=True)
    city = Column(String(80), nullable=True)
    postal_code = Column(String(10), nullable=True)

    #: The series an issued invoice's number is built from, and the next number
    #: in it. Serial assignment happens in one statement so two issues racing
    #: cannot take the same number; the unique index on invoices is the backstop.
    invoice_series_prefix = Column(String(8), nullable=True)
    next_invoice_serial = Column(Integer, nullable=False, server_default="1")
    first_invoice_issued_at = Column(DateTime(timezone=True), nullable=True)

    # -------------------------------------------------------------------------
    # BYON: Email (Resend)
    # Stored nullable — if absent, the system falls back to the global key.
    # The column holds a Fernet token; code reads the property below.
    # -------------------------------------------------------------------------
    _resend_api_key = Column("resend_api_key", String, nullable=True)
    # The identity recipients see. The address only applies when the workspace
    # has its own key, since that is the account that verified the domain; the
    # display name is theirs either way. See app/services/sender_identity.py.
    email_from_address = Column(String(254), nullable=True)
    email_from_name = Column(String(120), nullable=True)

    # -------------------------------------------------------------------------
    # BYON: WhatsApp (Meta Cloud API)
    # wa_phone_number_id is indexed: it is the lookup key used by the inbound
    # webhook handler to resolve which tenant owns an incoming message.
    # -------------------------------------------------------------------------
    _wa_access_token = Column("wa_access_token", String, nullable=True)
    wa_phone_number_id = Column(String, nullable=True, index=True)
    wa_business_account_id = Column(String, nullable=True)

    # -------------------------------------------------------------------------
    # BYON: payments (Razorpay, and whatever comes after it)
    #
    # The provider name is a plain column because it is a choice, not a secret.
    # The key id is a plain column too: it is the public half, the one that ends
    # up in a checkout page. The two secrets are Fernet tokens, like the other
    # BYON credentials, and code reads them through the properties below.
    #
    # All four are nullable. A workspace that has not connected a provider still
    # has a pay page; the page says so rather than pretending to take a card.
    # -------------------------------------------------------------------------
    payments_provider = Column(String(24), nullable=True)
    payments_key_id = Column(String(120), nullable=True)
    _payments_key_secret = Column("payments_key_secret", String, nullable=True)
    _payments_webhook_secret = Column("payments_webhook_secret", String, nullable=True)

    @property
    def payments_key_secret(self):
        """The payments secret: a Fernet token in the column, plain here."""
        return decrypt_value(self._payments_key_secret)

    @payments_key_secret.setter
    def payments_key_secret(self, value):
        """Encrypt on the way in, so the column never holds the plain value."""
        self._payments_key_secret = encrypt_value(value)

    @property
    def payments_webhook_secret(self):
        """The webhook signing secret: a Fernet token in the column, plain here."""
        return decrypt_value(self._payments_webhook_secret)

    @payments_webhook_secret.setter
    def payments_webhook_secret(self, value):
        """Encrypt on the way in, so the column never holds the plain value."""
        self._payments_webhook_secret = encrypt_value(value)

    # -------------------------------------------------------------------------
    # Message retention
    # How long this workspace keeps WhatsApp messages, in days. NULL means keep
    # them forever, which is the default: a workspace that has not decided
    # should not lose history to a default it never chose.
    #
    # A tenant's customers have erasure rights under India's DPDP Act, and a
    # workspace that keeps conversations indefinitely has no way to meet them.
    # The nightly prune reads this column; the erasure endpoint does not need
    # it, because erasing one person is not a retention question.
    # -------------------------------------------------------------------------
    message_retention_days = Column(Integer, nullable=True)

    # -------------------------------------------------------------------------
    # Assistant context window
    # How long the assistant may refer back to earlier questions in the same
    # conversation, in hours, measured from the last question asked. Default 24.
    #
    # The audit of a call never expires; this window is only about the personal
    # half (the question text, its arguments and the error text), which the
    # nightly expiry clears once the conversation has been idle that long.
    # -------------------------------------------------------------------------
    ai_context_ttl_hours = Column(Integer, nullable=False, server_default="24")

    # -------------------------------------------------------------------------
    # Activity retention
    # How long captured activity is kept, in days: email, calendar, pasted notes,
    # calls, transcripts. NULL means forever, the default, for the same reason
    # the message window defaults to forever.
    #
    # Measured from occurred_at, the date the thing happened, so an old email
    # forwarded today is as old as it is.
    # -------------------------------------------------------------------------
    activity_retention_days = Column(Integer, nullable=True)

    # --- BYON credentials: encrypted at rest ---
    # The columns store Fernet tokens. Everything outside this class reads and
    # writes the plain value through these properties, so no caller changes.

    @property
    def resend_api_key(self):
        """This workspace's own Resend key: a Fernet token in the column, plain here."""
        return decrypt_value(self._resend_api_key)

    @resend_api_key.setter
    def resend_api_key(self, value):
        """Encrypt on the way in, so the column never holds the plain value."""
        self._resend_api_key = encrypt_value(value)

    @property
    def wa_access_token(self):
        """This workspace's own WhatsApp token: a Fernet token in the column, plain here."""
        return decrypt_value(self._wa_access_token)

    @wa_access_token.setter
    def wa_access_token(self, value):
        """Encrypt on the way in, so the column never holds the plain value."""
        self._wa_access_token = encrypt_value(value)

    # ORM back-reference populated by EmailTemplate.tenant relationship.
    email_templates = relationship(
        "EmailTemplate",
        back_populates="tenant",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )
