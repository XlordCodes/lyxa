# app/models/lead_provenance.py
"""
Where an imported lead came from, and on what basis it may be messaged.

The lead row holds the person; this holds the claim that somebody is allowed to
contact them, with the file and line it came from. It is written once, in the
same transaction as the lead, and never updated.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, func

from app.database import Base

#: The bases an import may name. There is no "unknown": a list whose origin
#: nobody can state is refused at the door rather than messaged later.
CONSENT_BASES = ("customer_provided", "existing_relationship", "shared_list")

#: Where the row came from.
SOURCES = ("csv_import", "manual", "api")


class LeadProvenance(Base):
    __tablename__ = "lead_provenance"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    lead_id = Column(Integer, ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True)

    source = Column(String(32), nullable=False)
    source_file = Column(String(255), nullable=True)
    source_line = Column(Integer, nullable=True)
    consent_basis = Column(String(32), nullable=False)

    imported_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    imported_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
