# app/schemas/export_jobs.py
"""
The shape of an export job on the wire.

The status the screen polls, and the two facts it needs to say something true:
how many rows the file holds, and whether the cap cut it short. The file itself
is never named here; the download route is the only way to it.
"""

from datetime import datetime
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field


class ExportJobStart(BaseModel):
    """What the screen sends when someone presses export."""

    kind: Literal["contacts", "leads", "deals", "invoices"] = Field(
        ..., description="Which list to export"
    )
    filters: Optional[Dict[str, Any]] = Field(
        default=None, description="The filters the screen had at the time"
    )


class ExportJobResponse(BaseModel):
    """A job, as the screen reads it."""

    id: int
    kind: str
    status: str
    row_count: Optional[int] = None
    truncated: bool = False
    byte_size: Optional[int] = None
    error: Optional[str] = None
    created_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None

    model_config = {"from_attributes": True}
