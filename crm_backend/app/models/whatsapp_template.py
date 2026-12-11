# app/models/whatsapp_template.py
"""
Module: WhatsApp Templates
Context: Pod C - Integrations

A workspace's own message templates, as Meta sees them.

Meta will not let a business send a template it has not approved, and it will
not let one be sent outside the 24-hour customer service window at all. Before
this table the product had neither half: a send named a template string and
found out from Meta whether it existed, and a rejection lived only in Meta's
console. Both answers are things a workspace has to be able to read, so they are
stored here:

- ``status`` is Meta's own vocabulary, kept verbatim (DRAFT is ours: a template
  written here and not yet submitted).
- ``rejection_reason`` is Meta's reason, stored as it arrived so the person who
  wrote the template can act on it instead of guessing.
- ``meta_template_id`` is the handle the sync uses to match a local row to the
  remote one.

Nothing here is a copy of Meta's catalogue. A row exists because someone in this
workspace wrote it, and the sync updates those rows only.
"""

from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)

from app.database import Base

#: Meta's statuses, plus DRAFT for a template that has not been submitted.
TEMPLATE_STATUSES = ("DRAFT", "PENDING", "APPROVED", "REJECTED", "PAUSED", "DISABLED")

#: Meta's categories. AUTHENTICATION is one-time-passcode traffic.
TEMPLATE_CATEGORIES = ("MARKETING", "UTILITY", "AUTHENTICATION")

#: The statuses a template can be submitted from.
SUBMITTABLE_STATUSES = ("DRAFT", "REJECTED")


class WhatsAppTemplate(Base):
    """One template, in one language, owned by one workspace."""

    __tablename__ = "whatsapp_templates"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)

    # Meta's name rules: lower case, digits and underscores.
    name = Column(String(512), nullable=False)
    language = Column(String(16), nullable=False, server_default="en_US", default="en_US")
    category = Column(String(16), nullable=False)

    status = Column(String(16), nullable=False, server_default="DRAFT", default="DRAFT")
    # The components exactly as submitted: HEADER, BODY, FOOTER, BUTTONS.
    components = Column(JSON, nullable=False)

    meta_template_id = Column(String(64), nullable=True)
    # Meta's own words. Stored rather than summarised, because the person fixing
    # the template needs to see what was objected to.
    rejection_reason = Column(Text, nullable=True)

    submitted_at = Column(DateTime(timezone=True), nullable=True)
    last_synced_at = Column(DateTime(timezone=True), nullable=True)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default="now()",
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default="now()",
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        # One template per name per language per workspace: submitting the same
        # name twice is a mistake Meta answers with a duplicate error, so it is
        # refused here first.
        UniqueConstraint("tenant_id", "name", "language", name="uq_whatsapp_templates_name_language"),
        CheckConstraint(
            "status IN ('DRAFT', 'PENDING', 'APPROVED', 'REJECTED', 'PAUSED', 'DISABLED')",
            name="ck_whatsapp_templates_status",
        ),
        CheckConstraint(
            "category IN ('MARKETING', 'UTILITY', 'AUTHENTICATION')",
            name="ck_whatsapp_templates_category",
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<WhatsAppTemplate {self.name}/{self.language} {self.status}>"
