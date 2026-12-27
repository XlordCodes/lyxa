# app/models/mailbox_connection.py
"""
Module: Mailbox Connection
Context: A workspace's own mail account, connected so its threads can reach a
contact's timeline.

The tokens are the mailbox's keys, so they are stored encrypted with the same
Fernet helper the contact ID document uses, and no route returns them. A
disconnect is a soft delete: the history already filed against contacts stays
where it is, and reconnecting the same address starts a new connection rather
than resurrecting the old row's secrets.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import relationship

from app.core.security import decrypt_value, encrypt_value
from app.database import Base


class MailboxConnection(Base):
    """One mail account a workspace has connected, and the tokens to read it."""

    __tablename__ = "mailbox_connections"

    # The list asks "the live mailboxes in this workspace" on every page, so the
    # pair it filters on is the pair that is indexed.
    __table_args__ = (
        Index("ix_mailbox_connections_tenant_deleted", "tenant_id", "deleted_at"),
    )

    id = Column(Integer, primary_key=True)

    # Security boundary: a mailbox belongs to one workspace and is read nowhere else.
    tenant_id = Column(
        Integer,
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # "gmail" or "outlook". A closed pair, checked at the route.
    provider = Column(String(20), nullable=False)

    # The address as the provider spells it. Lower-cased on the way in, because
    # one mailbox written two ways is still one mailbox.
    address = Column(String(320), nullable=False)

    # Fernet tokens. Never selected into a response model, never logged.
    access_token_enc = Column(Text, nullable=False)
    refresh_token_enc = Column(Text, nullable=True)

    # The scopes the provider actually granted, as it spelled them.
    scopes = Column(String(500), nullable=True)

    # connected | error. "error" means the tokens stopped working and somebody
    # has to reconnect; the row stays so the reason is visible.
    status = Column(String(20), nullable=False, server_default="connected")

    last_synced_at = Column(DateTime(timezone=True), nullable=True)

    # When the access token stops working. A read refreshes it first rather than
    # waiting for the provider to say no.
    expires_at = Column(DateTime(timezone=True), nullable=True)

    # The provider's own words the last time it refused. Set with status="error",
    # so the screen can say why a mailbox stopped syncing instead of showing a
    # connection that looks fine and is not.
    last_error = Column(String(200), nullable=True)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # A disconnect, not a delete: the threads already filed stay filed.
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    @property
    def access_token(self) -> str:
        """The token in the clear, for the sync worker only."""
        return decrypt_value(self.access_token_enc)

    @access_token.setter
    def access_token(self, value: str) -> None:
        """Store the token encrypted. There is no setter that writes it in the clear."""
        self.access_token_enc = encrypt_value(value)

    @property
    def refresh_token(self) -> str:
        """The refresh token in the clear, for the sync worker only."""
        return decrypt_value(self.refresh_token_enc)

    @refresh_token.setter
    def refresh_token(self, value: str) -> None:
        """Store the refresh token encrypted; a provider that grants none stores nothing."""
        self.refresh_token_enc = encrypt_value(value) if value else None
