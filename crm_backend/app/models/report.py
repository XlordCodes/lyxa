# app/models/report.py
"""
A saved report: a dataset, the columns to show, the filters and the grouping.

The definition is data, not a query: nothing here is SQL, and nothing here can
name a column the registry in app/reports/datasets.py does not declare. That is
what makes a saved report safe to run again later - it is re-validated every
time, so a report saved before a column was removed is refused with its name
rather than failing in the middle of a query.
"""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from app.database import Base


class Report(Base):
    """One workspace's saved report."""

    __tablename__ = "reports"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    #: Which dataset, by the registry's key.
    dataset = Column(String(40), nullable=False)
    #: The columns to show, in order, by their registry keys.
    columns = Column(JSON, nullable=False)
    #: [{column, op, value}], each one checked against the registry's ops.
    filters = Column(JSON, nullable=False, default=list)
    #: Optional: group by these column keys, and the numbers are summed.
    group_by = Column(JSON, nullable=False, default=list)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_reports_tenant_name"),)
