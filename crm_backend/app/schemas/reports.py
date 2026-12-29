# app/schemas/reports.py
"""The vocabulary a screen builds a report from, and what a saved report looks like."""

from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class ColumnOut(BaseModel):
    """One column a report may show, and how it may be filtered."""

    key: str
    label: str
    kind: str
    ops: List[str]


class DatasetOut(BaseModel):
    """One dataset and its columns, so a screen can render the choices."""

    key: str
    label: str
    columns: List[ColumnOut]


class ReportFilterIn(BaseModel):
    column: str
    op: str = "eq"
    value: Any


class ReportIn(BaseModel):
    name: str
    dataset: str
    columns: List[str] = Field(min_length=1)
    filters: List[ReportFilterIn] = []
    group_by: List[str] = []


class ReportOut(BaseModel):
    id: int
    name: str
    dataset: str
    columns: List[str]
    filters: List[ReportFilterIn] = []
    group_by: List[str] = []
    created_at: Optional[datetime] = None


class ReportRunOut(BaseModel):
    """What a report answered: the header, the rows, and whether there was more."""

    header: List[str]
    rows: List[List[Any]]
    truncated: bool = False
