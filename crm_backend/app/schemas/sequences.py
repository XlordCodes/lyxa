# app/schemas/sequences.py
"""What a sequence looks like going in, and what comes back."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class SequenceStepIn(BaseModel):
    """One step: wait, then do this."""

    wait_minutes: int = Field(default=0, ge=0)
    action: str = "send_template"
    channel: Optional[str] = None
    template_id: Optional[int] = None
    task_title: Optional[str] = None


class SequenceStepOut(BaseModel):
    position: int
    wait_minutes: int
    action: str
    channel: Optional[str] = None
    template_id: Optional[int] = None
    task_title: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class SequenceIn(BaseModel):
    name: str
    trigger: str


class SequenceStepsIn(BaseModel):
    steps: List[SequenceStepIn]


class SequenceEnableIn(BaseModel):
    enabled: bool


class SequenceOut(BaseModel):
    id: int
    name: str
    trigger: str
    enabled: bool
    created_at: Optional[datetime] = None
    steps: List[SequenceStepOut] = []


class SequenceRunOut(BaseModel):
    id: int
    sequence_id: int
    step_position: int
    subject_type: str
    subject_id: int
    due_at: datetime
    state: str
    reason: Optional[str] = None
    ran_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class SequenceRunDueOut(BaseModel):
    done: int = 0
    skipped: int = 0
    failed: int = 0
    stopped: int = 0
