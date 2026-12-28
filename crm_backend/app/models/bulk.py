# app/models/bulk.py
"""
Module: Bulk Messaging Models
Context: Pod C - Marketing & Broadcasts

Defines entities for high-volume messaging jobs.
- BulkJob: The parent container for a broadcast campaign.
- BulkMessage: Individual message status tracking.
- EmailQueue: Persistent queue for transactional emails.
"""

from sqlalchemy import Column, Integer, String, Text, DateTime, JSON, ForeignKey, func
from sqlalchemy.orm import relationship
from app.database import Base

class BulkJob(Base):
    """
    Represents a broadcast campaign (e.g., "Holiday Sale Alert").
    """
    __tablename__ = "bulk_jobs"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False) # Security Boundary

    template_name = Column(String, nullable=False)
    language_code = Column(String, default="en_US")
    
    # Marketing Channel
    channel = Column(String, default="whatsapp", index=True)

    # What the campaign is called, the segment it was built from, and what each
    # template variable means. Stored so a campaign can be read back months
    # later without the segment that built it still existing.
    name = Column(String(160), nullable=True)
    segment_id = Column(Integer, ForeignKey("segments.id", ondelete="SET NULL"), nullable=True)
    personalisation = Column(JSON, nullable=True)
    email_subject = Column(String, nullable=True)
    email_body = Column(Text, nullable=True)
    
    # Status: 'queued', 'scheduled', 'running', 'completed', 'failed'
    status = Column(String, default="queued", index=True)
    
    scheduled_at = Column(DateTime(timezone=True), nullable=True)

    #: When this campaign entered the queue - handed to the broker, and not yet
    #: started by a worker. Written with the status change, in the same commit, so
    #: "queued" always says since when. The reaper in bulk_service.py reads it to
    #: tell a campaign waiting its turn from one nothing is ever going to start.
    queued_at = Column(DateTime(timezone=True), nullable=True)

    #: When the worker last moved this campaign forward. Written as it works, so a
    #: row whose marker is old is a row nothing is working on: without it a dead
    #: worker and a slow one look the same, and the campaign says "running" for
    #: ever. Nullable - the campaigns that predate this have no marker to
    #: backfill, and the reaper falls back to started_at rather than a guess.
    last_progress_at = Column(DateTime(timezone=True), nullable=True)

    #: Why a campaign stopped, in words somebody can read on the campaign screen.
    #: Set when a run fails and when the reaper stops one that never started.
    last_error = Column(Text, nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Who launched it. The notification when the campaign stops is theirs, and
    # before this nothing recorded who that was.
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    
    # Template variables (e.g., Header image, dynamic text)
    components = Column(JSON, default=list)

    # Relationships
    messages = relationship("BulkMessage", back_populates="job", cascade="all, delete-orphan")


class BulkMessage(Base):
    """
    Represents a single message within a Job.
    Used for tracking individual delivery status and retries.
    """
    __tablename__ = "bulk_messages"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, ForeignKey("bulk_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    #: The tenant, on the row itself. This table holds a phone number and the
    #: words that were sent to it, which is customer data rather than a detail of
    #: the job it belongs to.
    tenant_id = Column(Integer, nullable=False, index=True)

    to_number = Column(String, nullable=False, index=True)

    # Who this row is for, and the words they were sent. The report reads both
    # back from the send rather than rebuilding them from the campaign plan.
    contact_id = Column(
        Integer, ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    rendered = Column(Text, nullable=True)
    
    # Status: 'pending', 'sent', 'failed'
    status = Column(String, default="pending", index=True)
    
    # External ID from WhatsApp (WAMID) for tracking read receipts later
    whatsapp_message_id = Column(String, nullable=True, index=True)
    
    attempts = Column(Integer, default=0)
    last_error = Column(Text, nullable=True)
    
    job = relationship("BulkJob", back_populates="messages")


class EmailQueue(Base):
    """
    Persistent queue for transactional emails.
    Decouples the API from the SMTP server to handle spikes/failures.
    """
    __tablename__ = "email_queue"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    
    to_email = Column(String, nullable=False)
    subject = Column(String, nullable=False)
    template_name = Column(String, nullable=False)
    context = Column(JSON, nullable=True)
    
    status = Column(String, default="pending", index=True)
    attempts = Column(Integer, default=0)
    last_error = Column(Text, nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())