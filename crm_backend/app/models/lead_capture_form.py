# app/models/lead_capture_form.py
"""
Module: Lead Capture Form
Context: The form a shop puts on its own website

One row per workspace: the token that appears in the form's action URL, whether
the form is on, and nothing else. It is off when it is created and it stays off
until somebody in the workspace turns it on, because this is the one endpoint in
the product that writes for anyone on the internet.

The token is the whole secret. A request carrying a token that matches nothing
gets exactly the same answer as one that matches, so the endpoint cannot be used
to find out which tokens exist - and therefore which workspaces do.
"""

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint, func

from app.database import Base


class LeadCaptureForm(Base):
    __tablename__ = "lead_capture_forms"

    __table_args__ = (
        # One form per workspace: the address is the workspace's, and a second
        # row would be a second form nobody meant to make.
        UniqueConstraint("tenant_id", name="uq_lead_capture_forms_tenant"),
        UniqueConstraint("token", name="uq_lead_capture_forms_token"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False)

    #: What goes in the form's action URL. Rotating it is how a shop stops a form
    #: that got scraped; the old token then answers like any other unknown one.
    token = Column(String(64), nullable=False, index=True)
    label = Column(String(120), nullable=False, default="Website form", server_default="Website form")

    #: Off until a workspace turns it on. A default of true would start accepting
    #: strangers' details on every deployment that ran the migration.
    enabled = Column(Boolean, nullable=False, default=False, server_default="false")

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
