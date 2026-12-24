"""
The shapes a broadcast takes going in and coming out: the job, its rows, and the allowance left for it.

A job comes in as a message and a list of recipients, and comes back as a status
with counts, because a caller watching a broadcast of ten thousand messages needs
the numbers rather than the rows.
"""

# app/schemas/bulk.py
from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional, Dict, Any
from datetime import datetime

# ----------------------------
# BulkMessage Schemas
# ----------------------------

class BulkMessageBase(BaseModel):
    to_number: str
    status: str

class BulkMessage(BulkMessageBase):
    id: int
    attempts: int
    last_error: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

# ----------------------------
# BulkJob Schemas
# ----------------------------

class BulkJobCreate(BaseModel):
    """Schema for creating a new bulk messaging job."""
    channel: str = Field("whatsapp", description="Channel: 'whatsapp' or 'email'.")
    template_name: str = Field("", description="WhatsApp template name. Required for WhatsApp channel.")
    language_code: str = Field("en_US", description="Language code.")
    numbers: List[str] = Field(default_factory=list, description="List of phone numbers for WhatsApp.")
    emails: List[str] = Field(default_factory=list, description="List of email addresses for Email channel.")
    email_subject: Optional[str] = Field(None, description="Email subject line.")
    email_body: Optional[str] = Field(None, description="Email body content.")
    scheduled_at: Optional[datetime] = Field(None, description="Schedule time.")
    components: Optional[List[dict]] = Field(None, max_length=50, description="Template variables.")


class BulkJobResponse(BaseModel):
    """Schema for the response after creating a job."""
    id: int
    tenant_id: int          # <--- ADDED (Matches DB)
    channel: str = "whatsapp"
    template_name: str
    language_code: str
    components: Optional[List[dict]] = None
    status: str
    created_at: datetime
    
    model_config = ConfigDict(from_attributes=True)

class BulkJobStatus(BaseModel):
    """Schema for checking status."""
    id: int
    status: str
    created_at: datetime
    messages: List[BulkMessage]

    model_config = ConfigDict(from_attributes=True)

class SendAllowanceResponse(BaseModel):
    """How much of the day's sending allowance is left, for the bar a person sees."""

    limit: int
    used: int
    remaining: Optional[int] = None
    percent_used: Optional[int] = None
    resets_in_seconds: Optional[int] = None
