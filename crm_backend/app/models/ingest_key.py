# app/models/ingest_key.py
"""
Module: Ingest Keys
Context: Pod C - AI Access.

The credential that lets something outside the app put a message into one
workspace: a mail provider forwarding to an address, a calendar poller, a script
posting an email.

Treated as a credential, because it is the only thing between the internet and a
workspace's inbox:

- **Unguessable.** The secret is 32 random bytes, url-safe. It is generated once
  and returned once; nothing stores it.
- **Not stored.** ``key_hash`` is a SHA-256 of the secret and ``prefix`` is the
  first few characters, kept only so a person can tell two keys apart in a list.
  A stolen database gives away no working key.
- **Scoped.** One row, one workspace. There is no key that reaches two tenants,
  and the tenant is read from the key, never from the request.
- **Revocable and rotatable.** ``revoked_at`` refuses the key from that moment;
  rotating issues a new row and revokes the old one in the same transaction.

``feed_url`` is the calendar feed this key polls. It lives here rather than in
settings because it is per workspace, and because revoking the key has to stop
the polling with it.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.sql import func

from app.database import Base


class IngestKey(Base):
    __tablename__ = "ingest_keys"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)

    # What a person sees in the list: "Mail forwarder (aB3xY9q1...)".
    label = Column(String(120), nullable=False, default="Ingest key")
    prefix = Column(String(16), nullable=False, index=True)
    key_hash = Column(String(64), nullable=False)

    # Calendar polling for this workspace, if it has one.
    feed_url = Column(String(1000), nullable=True)
    feed_last_polled_at = Column(DateTime(timezone=True), nullable=True)
    feed_last_error = Column(String(300), nullable=True)

    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_ingest_keys_tenant_prefix", "tenant_id", "prefix"),
    )
