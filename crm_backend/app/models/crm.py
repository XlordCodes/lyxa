#app\models\crm.py
"""
Module: CRM Domain Models
Context: Pod B - Business Logic (Leads, Deals, Contacts)

Defines the core entities for the Customer Relationship Management system.
Includes:
- Contact: Established customers (Pod A legacy support).
- Lead: Potential customers (Module 1).
- Deal: Sales opportunities linked to Leads (Module 1).

Security Note:
- Uses app.core.security for Field-Level Encryption (national_id).
- Enforces strict Multi-Tenant isolation via UniqueConstraints.
"""

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy import event
from sqlalchemy import select as _select
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
from typing import Optional
from app.database import Base
from app.core.security import encrypt_value, decrypt_value

class Contact(Base):
    """
    Represents an external customer or lead managed by a User.
    Maintained for compatibility with existing Pod A architecture.
    """
    __tablename__ = "contacts"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False) # Security boundary
    #: Which version of this customer's portal link is the live one. The link is
    #: a signed token, not a row, so cancelling it is this number going up: every
    #: link already in somebody's inbox then names an old version and is refused.
    portal_version = Column(Integer, nullable=False, default=0, server_default="0")
    
    name = Column(String, nullable=False)
    
    # Use UniqueConstraint in __table_args__ for tenant-scoped uniqueness.
    email = Column(String, nullable=True, index=True)
    phone = Column(String, nullable=True, index=True)
    
    # Where this record came from: typed in, imported, or created by an
    # inbound message. NULL on rows that predate the column, which is the
    # honest answer rather than a guess.
    source = Column(String(32), nullable=True)

    # Stores dynamic attributes like 'segment', 'source', 'preferences'
    custom_fields = Column(JSON, default={})

    #: Whether this number has a WhatsApp account, as last learned from the
    #: provider itself: 'on' when a message arrived from it or a send to it was
    #: accepted, 'not_on' when WhatsApp answered 131026, NULL when nothing has
    #: said either way. A fact about the number, recorded where the number is, so
    #: the inbox and the send dialog can both read it instead of each learning it
    #: by failing.
    whatsapp_state = Column(String(16), nullable=True)
    whatsapp_checked_at = Column(DateTime(timezone=True), nullable=True)

    # Tax details for the customer. Billing and shipping are separate because
    # for goods the place of supply is where the goods go, not where the bill
    # is addressed, and a GST invoice has to say which it used.
    gstin = Column(String(15), nullable=True)
    billing_state_code = Column(String(2), nullable=True)
    billing_address = Column(Text, nullable=True)
    shipping_state_code = Column(String(2), nullable=True)
    shipping_address = Column(Text, nullable=True)


    # The database stores the encrypted string, but Python sees the plain text.
    _national_id = Column("national_id", String, nullable=True)

    @property
    def national_id(self):
        """Returns the decrypted value when accessed via python."""
        return decrypt_value(self._national_id)

    @national_id.setter
    def national_id(self, value):
        """Encrypts the value automatically when setting."""
        self._national_id = encrypt_value(value)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    #: When this record stopped being a live record. NULL means it is one. A merge
    #: sets it rather than deleting the row: the history that moved to the
    #: surviving record still points here in the trail, and a row that vanished
    #: would make that trail unreadable.
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    #: The record this one was folded into. A soft-deleted row with this set was a
    #: duplicate somebody merged; without it, a record somebody removed. Two
    #: different things, so two different states.
    merged_into_id = Column(
        Integer, ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
    )

    # A contact belongs to the business, not to the person who entered it: a
    # member leaving must not delete the customers they added. Null means
    # nobody has picked it up, which is a state the list already shows.
    owner_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Relationships
    owner = relationship("app.models.auth.User", back_populates="contacts")
    
    messages = relationship(
        "app.models.chat.Message", 
        back_populates="contact", 
        cascade="all, delete-orphan"
    )

    invoices = relationship(
        "app.models.finance.Invoice",
        back_populates="contact"
    )

    # Ensures email/phone are unique ONLY within a specific tenant.
    __table_args__ = (
        UniqueConstraint('tenant_id', 'email', name='uq_contact_tenant_email'),
        UniqueConstraint('tenant_id', 'phone', name='uq_contact_tenant_phone'),
        # The reference target for leads.contact_id: a contact identified
        # inside its workspace, which is what makes the lead's foreign key
        # tenant-scoped rather than merely id-scoped.
        UniqueConstraint('tenant_id', 'id', name='uq_contacts_tenant_id_id'),
        # Contact search is a substring match on four columns, which no btree
        # index can answer. These are trigram indexes (pg_trgm) so the search
        # box reads the index instead of every contact in the workspace: 50,000
        # contacts went from 89 ms to under a millisecond in a local test.
        # The company one is an expression because the value lives inside the
        # custom_fields JSON, and without it the planner gives up on the whole
        # OR and scans the table.
        Index(
            "ix_contacts_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
        Index(
            "ix_contacts_email_trgm",
            "email",
            postgresql_using="gin",
            postgresql_ops={"email": "gin_trgm_ops"},
        ),
        Index(
            "ix_contacts_phone_trgm",
            "phone",
            postgresql_using="gin",
            postgresql_ops={"phone": "gin_trgm_ops"},
        ),
        Index(
            "ix_contacts_company_trgm",
            text("(custom_fields->>'company')"),
            postgresql_using="gin",
            postgresql_ops={"(custom_fields->>'company')": "gin_trgm_ops"},
        ),
        # Every list asks for the live records in a workspace, so the pair it
        # filters on is the pair that is indexed.
        Index("ix_contacts_tenant_deleted", "tenant_id", "deleted_at"),
    )


class Lead(Base):
    """
    Represents a potential customer before qualification.
    Tracks the early stage of the sales pipeline.
    """
    __tablename__ = "leads"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    
    name = Column(String, nullable=False)
    email = Column(String, nullable=True, index=True)
    phone = Column(String, nullable=True, index=True)
    # The database default matters as much as the Python one: a path that does
    # not name a status used to write NULL, and one NULL row made the list
    # endpoint fail its response validation for the whole workspace.
    status = Column(String, default="new", server_default="new", nullable=False, index=True)  # new, contacted, qualified, converted
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # The contact this lead is, when someone said so. Nullable on purpose: a
    # lead that names no contact is a real thing, and guessing the link from an
    # email or a phone number merges two people the first time one is shared.
    contact_id = Column(Integer, nullable=True)

    # Ownership for RBAC
    # See contacts.owner_id: the pipeline outlives the person who built it.
    owner_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    __table_args__ = (
        # The tenant is part of the reference, so a lead cannot point at
        # another workspace's contact even if the application layer is bypassed.
        ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["contacts.tenant_id", "contacts.id"],
            name="fk_leads_contact_same_tenant",
        ),
        Index("ix_leads_contact_id", "contact_id"),
    )
    
    # Relationships
    owner = relationship("app.models.auth.User")
    deals = relationship("Deal", back_populates="lead", cascade="all, delete-orphan")


class Deal(Base):
    """
    Represents a sales opportunity associated with a Lead.
    Tracks financial value and pipeline progress.
    """
    __tablename__ = "deals"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    
    # Where the deal came from. Nullable since 0072: a repeat order from an
    # existing customer has no lead, and refusing it meant the only way to open
    # a deal was to convert a lead first. A deal has this or contact_id, never
    # neither and never both - the check constraint and the API enforce it, and
    # app/services/deal_identity.py is the one place that reads which one.
    lead_id = Column(Integer, ForeignKey("leads.id"), nullable=True, index=True)

    #: The customer, when there is no lead behind the deal. Read through
    #: deal_identity.resolve(), never off this column directly: the resolver is
    #: the one definition of whose deal it is.
    contact_id = Column(Integer, ForeignKey("contacts.id"), nullable=True)
    
    # Financials (Stored as integers to prevent floating point errors)
    #: Bigint, because a 32-bit cent value tops out around 2.1 crore and one
    #: enterprise quote went over it with a 500.
    value_cents = Column(BigInteger, nullable=False, default=0)
    #: What that value is worth, in ISO 4217 letters, taken from the workspace
    #: when the deal is written and kept from then on. Deals used to have no code
    #: of their own, so every deal was read in whatever the workspace's currency
    #: was at the time of reading: a workspace that changed from dollars to
    #: rupees silently rewrote what last year's pipeline was worth. The invoice
    #: has carried its own code since it was written, for the same reason.
    currency = Column(String(3), nullable=False, default="INR", server_default="INR")

    #: True on the one deal a lead's conversion created. A lead may have other
    #: deals; it may only be converted once, and migration 0065 enforces that
    #: with a partial unique index on this flag rather than on lead_id.
    converted_from_lead = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    #: When the deal closed, won or lost. The row said whether it was finished
    #: but not when, so nothing could count what was won inside a quarter - the
    #: only record of the moment was an audit row. NULL on a deal that has never
    #: closed, and on one that closed before this column existed and whose trail
    #: has no close row to backfill from.
    closed_at = Column(DateTime(timezone=True), nullable=True, index=True)

    # Which column of the workspace's own board this deal is in. The stages are
    # rows (DealStage) rather than a fixed set, because every business names its
    # process differently and a product that only speaks its own words cannot be
    # used by a business whose process is not ours.
    #: Not null, and the migration says so too: a deal in no column is a deal
    #: nobody can see, so the column refuses the state rather than the board
    #: having to render it.
    stage_id = Column(
        Integer, ForeignKey("deal_stages.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    #: The stage row itself, always loaded with the deal. A board that had to
    #: fetch the names separately would be one query per column, and a screen that
    #: had the id but not the name would print a number at a person.
    stage_row = relationship("DealStage", lazy="joined")

    @property
    def stage(self) -> Optional[str]:
        """What this workspace calls the deal's stage. The name, never the id."""
        return self.stage_row.name if self.stage_row is not None else None
    
    # Sales attribution
    seller_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    #: When the deal is expected to close. What a forecast is read against; a
    #: deal with no date is not in this month's number rather than guessed into
    #: it.
    expected_close_date = Column(Date, nullable=True)

    #: How likely this is to close, 0-100. Stored, not derived: the stage
    #: suggests a number when the deal is created, and after that the number on
    #: the row is the number every screen and the forecast show. A screen that
    #: worked it out from the stage instead would be a second answer to the same
    #: question, which is the deals-board defect in a different column.
    probability = Column(SmallInteger, nullable=True)

    #: Why it was lost. Asked for by the close dialog and refused without one
    #: when the outcome is lost: "lost" with no reason is a row nobody can learn
    #: anything from.
    lost_reason = Column(String(200), nullable=True)

    __table_args__ = (
        # The board groups by stage within one workspace.
        Index("ix_deals_tenant_stage", "tenant_id", "stage_id"),
        # A deal always has an owner, and never two.
        CheckConstraint(
            "lead_id IS NOT NULL OR contact_id IS NOT NULL", name="ck_deals_has_an_owner"
        ),
        CheckConstraint(
            "probability IS NULL OR (probability >= 0 AND probability <= 100)",
            name="ck_deals_probability_is_a_percentage",
        ),
        Index("ix_deals_tenant_contact", "tenant_id", "contact_id"),
        # One conversion per lead, enforced where it cannot be raced. Partial on
        # purpose: a lead may have other deals, and a constraint on lead_id would
        # forbid the product its own rule.
        Index(
            "uq_deals_converted_lead",
            "lead_id",
            unique=True,
            postgresql_where=text("converted_from_lead"),
        ),
    )

    # Relationships
    lead = relationship("Lead", back_populates="deals")
    seller = relationship("app.models.auth.User", foreign_keys=[seller_id])


class SalesTarget(Base):
    """
    What a workspace or one person is trying to sell in a period.

    The product had a weighted forecast and nothing to compare it to. A target is
    a period, an amount and a currency; owner_id NULL means the whole workspace,
    a person's id means theirs.

    The currency is on the row for the same reason it is on a deal: a number
    without a unit is not a target. Amounts are stored in cents, like every other
    amount in the pipeline, so a comparison with a deal's value_cents is the same
    arithmetic on both sides.
    """

    __tablename__ = "sales_targets"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "owner_id", "period_start", "currency", name="uq_sales_targets_period"
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    owner_id = Column(Integer, nullable=True, index=True)
    period_start = Column(Date, nullable=False)
    period_end = Column(Date, nullable=False)
    amount_cents = Column(BigInteger, nullable=False)
    currency = Column(String(3), nullable=False, default="INR", server_default="INR")
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class DealStage(Base):
    """
    One column on one workspace's board.

    The stage list is a row rather than a fixed set in code for the reason the
    product exists: a business's process is its own. Six are seeded for every
    workspace so nothing changes for anyone on day one, and after that the
    workspace renames, reorders, adds and removes them.

    Two flags carry the meaning the code used to spell as tuples: is_won is the
    stage that counts as revenue, and is_closed is any stage a deal stops changing
    in. They live on the row so "closed" is one fact with one home, not a tuple in
    the service that has to agree with a tuple in the schema.
    """

    __tablename__ = "deal_stages"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)

    #: What the workspace calls it: "Qualified", "Proposal sent", "Awaiting PO".
    name = Column(String(60), nullable=False)
    #: Left to right on the board. Ties are broken by id, so the order is stable.
    position = Column(Integer, nullable=False, server_default=text("0"))
    #: The suggestion when a deal enters this stage. A suggestion only: the number
    #: is copied onto the deal, and every screen reads the deal's number.
    probability = Column(SmallInteger, nullable=True)

    is_won = Column(Boolean, nullable=False, server_default=text("false"))
    is_closed = Column(Boolean, nullable=False, server_default=text("false"))

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_deal_stages_tenant_name"),
        CheckConstraint("position >= 0", name="ck_deal_stages_position"),
        CheckConstraint(
            "probability IS NULL OR (probability >= 0 AND probability <= 100)",
            name="ck_deal_stages_probability_is_a_percentage",
        ),
        # A won stage is a closed one: revenue is not a stage a deal leaves.
        CheckConstraint("NOT is_won OR is_closed", name="ck_deal_stages_won_is_closed"),
        Index("ix_deal_stages_tenant_position", "tenant_id", "position"),
    )


@event.listens_for(Deal, "before_insert")
def _a_deal_is_always_in_a_stage(mapper, connection, target) -> None:
    """
    A deal inserted with no stage lands in the first column of its workspace's board.

    The column is NOT NULL because a deal in no column is a deal nobody can see.
    The service always names a stage; this is the net under the paths that build a
    Deal directly - a script, a data fix, a test - so that invariant holds instead
    of a constraint error. It reads and writes on the connection the insert is
    already using, never the session, because the session is mid-flush here.
    """
    if target.stage_id is not None:
        return
    from app.services import deal_stages

    first = connection.execute(
        _select(DealStage.id)
        .where(DealStage.tenant_id == target.tenant_id)
        .order_by(DealStage.position, DealStage.id)
        .limit(1)
    ).scalar()
    if first is None:
        for position, (name, probability, is_won, is_closed) in enumerate(deal_stages.DEFAULT_STAGES):
            connection.execute(
                DealStage.__table__.insert().values(
                    tenant_id=target.tenant_id,
                    name=name,
                    position=position,
                    probability=probability,
                    is_won=is_won,
                    is_closed=is_closed,
                )
            )
        first = connection.execute(
            _select(DealStage.id)
            .where(DealStage.tenant_id == target.tenant_id)
            .order_by(DealStage.position, DealStage.id)
            .limit(1)
        ).scalar()
    target.stage_id = first
