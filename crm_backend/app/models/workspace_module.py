# app/models/workspace_module.py
"""
Module: Workspace Modules
Context: Core Architecture

Which modules one workspace has switched on.

A row exists only where someone made a choice. A workspace with no rows at all
has every module, which is what every workspace had before modules existed, so
this table cannot silently take a feature away from a business that never asked
for it.

``enabled`` is stored rather than inferred from the row's presence so a module
can be turned off and back on without the history of the decision disappearing
from the row's timestamps.
"""

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint

from app.database import Base


class WorkspaceModule(Base):
    """One workspace's explicit choice about one module."""

    __tablename__ = "workspace_modules"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    module = Column(String(32), nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)

    updated_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default="now()",
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        # One row per workspace per module: the enabled flag is the decision.
        UniqueConstraint("tenant_id", "module", name="uq_workspace_modules_tenant_module"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<WorkspaceModule {self.module}={self.enabled}>"
