# app/models/export_job.py
"""
An export that is being built in the background.

The streaming route answers a small workspace in one request, but a workspace
with tens of thousands of rows would hold the connection open for as long as the
file takes. A job moves that work off the request: the row is the record of what
was asked for, what came out, and where the finished file is.

The file itself is never served from its name. ``stored_name`` is a random name
we chose, and the only way to read it is the download route, which checks the
workspace first and refuses a job that has expired.
"""

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    func,
    false,
    text,
)

from app.database import Base

#: What a job can be asked for. The same four datasets the screens export.
KINDS = ("contacts", "leads", "deals", "invoices")

#: queued -> running -> ready, or failed. Nothing goes backwards.
STATUSES = ("queued", "running", "ready", "failed")


class ExportJob(Base):
    __tablename__ = "export_jobs"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False)

    kind = Column(String(24), nullable=False)
    status = Column(String(16), nullable=False, server_default="queued", index=True)

    # Who asked. The file is theirs to fetch, and the audit row names them.
    requested_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # The filters the screen had when the button was pressed, kept so the file
    # can be explained later: this export was "contacts matching q=acme".
    filters = Column(JSON, nullable=True)

    row_count = Column(Integer, nullable=True)
    truncated = Column(Boolean, nullable=False, server_default=false())

    # Where the finished file is, and how big. The name is ours, not the
    # caller's, and is only ever turned into a path under the storage root.
    stored_name = Column(String(64), nullable=True)
    byte_size = Column(Integer, nullable=True)

    # Why it failed, in words the person who asked can act on.
    error = Column(Text, nullable=True)

    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    # After this the file is deleted and the download route refuses the job.
    expires_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # The list of a workspace's own exports, newest first.
        Index("ix_export_jobs_tenant_created", "tenant_id", "created_at"),
        # The retention sweep looks only at jobs that still have a file.
        Index(
            "ix_export_jobs_expiry",
            "expires_at",
            postgresql_where=text("stored_name IS NOT NULL"),
        ),
    )
