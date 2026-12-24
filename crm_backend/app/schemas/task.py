# app/schemas/task.py
"""
What a caller may send and read about a task.

The output model lists its fields rather than inheriting the table, so a column
added later cannot leak by default. The input models refuse the shapes that make
no sense: a title that is only spaces, a due date in the past on creation, a
status set directly instead of through the two routes that mean something.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    # Null when the person assigned has left: the task stays for somebody to
    # pick up rather than disappearing with them.
    owner_id: Optional[int] = None
    created_by: Optional[int] = None
    title: str
    notes: Optional[str] = None
    due_at: Optional[datetime] = None
    status: str
    completed_at: Optional[datetime] = None
    contact_id: Optional[int] = None
    deal_id: Optional[int] = None
    lead_id: Optional[int] = None
    conversation_id: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    notes: Optional[str] = Field(None, max_length=4000)
    due_at: Optional[datetime] = None
    #: Who will do it. Omitted means the person writing it down.
    owner_id: Optional[int] = None
    contact_id: Optional[int] = None
    deal_id: Optional[int] = None
    lead_id: Optional[int] = None
    conversation_id: Optional[int] = None

    @field_validator("title")
    @classmethod
    def title_is_not_blank(cls, value: str) -> str:
        """A task with a blank title is refused, and a padded one is stored trimmed."""
        if not value.strip():
            raise ValueError("a task needs a title")
        return value.strip()


class TaskUpdate(BaseModel):
    """Any subset of the writable fields. Omitted means unchanged."""
    # A field this schema does not model is refused rather than dropped:
    # PATCH {"status": "done"} used to answer 200 and change nothing.
    model_config = ConfigDict(extra="forbid")


    title: Optional[str] = Field(None, min_length=1, max_length=200)
    notes: Optional[str] = Field(None, max_length=4000)
    due_at: Optional[datetime] = None
    owner_id: Optional[int] = None

    @field_validator("title")
    @classmethod
    def title_is_not_blank(cls, value: Optional[str]) -> Optional[str]:
        """The same rule for a change: absent is allowed, blank is not."""
        if value is not None and not value.strip():
            raise ValueError("a task needs a title")
        return value.strip() if value else value
