# app/models/stored_file.py
"""
Module: Stored Files
Context: Documents carried with a record

One row per file. The name on disk is ours; the name a person typed is data,
used only when the file is downloaded.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, func

from app.database import Base


class StoredFile(Base):
    __tablename__ = "stored_files"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    filename = Column(String(200), nullable=False)
    stored_name = Column(String(64), nullable=False, unique=True)
    mime_type = Column(String(64), nullable=False)
    byte_size = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    uploaded_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
