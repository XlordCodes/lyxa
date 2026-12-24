# app/services/ingest_key_service.py
"""
Module: Ingest Keys Service
Context: Pod C - AI Access.

Issues and checks the credential that lets the outside world put a message into
one workspace. Everything here is written on the assumption that this key is the
only thing between the internet and a workspace's inbox:

- The secret is 32 random bytes from ``secrets``, returned once and never
  stored. ``key_hash`` is a SHA-256 of it.
- A lookup compares hashes with ``hmac.compare_digest``, so a wrong key costs the
  same time as a right one and cannot be guessed a character at a time.
- A revoked key is refused before anything else happens, and rotation revokes
  the old key in the same transaction that issues the new one.
- The workspace comes from the key row, never from the request body. A caller
  cannot name a tenant.
- Nothing logs the secret, and nothing returns it after creation.
"""

import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.ingest_key import IngestKey

logger = logging.getLogger(__name__)

# url-safe base64: letters, digits, dash and underscore.
_SECRET_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,120}$")
PREFIX_LENGTH = 8
SECRET_BYTES = 32


class IngestKeyError(ValueError):
    """A key request the service refuses, with a message safe to show."""


class IngestKeyNotFound(IngestKeyError):
    """No such key in this workspace.

    Separate from a refusal so a route can answer 404, which is what a caller
    from another workspace must see: the same answer as an id that never
    existed. A 422 here would confirm the id exists somewhere.
    """


@dataclass(frozen=True)
class ResolvedKey:
    """What a valid key tells us: which workspace, and which key row."""

    key_id: int
    tenant_id: int
    prefix: str


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _new_secret() -> str:
    return secrets.token_urlsafe(SECRET_BYTES)


def forward_address(secret: str) -> str:
    """The address a mail provider forwards to. The local part is the secret."""
    return f"{secret}@{settings.INGEST_EMAIL_DOMAIN}"


def address_prefix(address: str) -> Optional[str]:
    """The local part of a forward-to address, if it looks like one."""
    if not address or "@" not in address:
        return None
    local = address.rsplit("@", 1)[0].strip().strip("<>")
    # Providers sometimes wrap it as "Name <local@domain>".
    if "<" in address:
        inner = address[address.find("<") + 1 : address.find(">")] if ">" in address else address
        local = inner.rsplit("@", 1)[0].strip()
    return local or None


class IngestKeyService:
    def __init__(self, db: Session):
        self.db = db

    # --- issuing ---------------------------------------------------------

    def create(
        self, tenant_id: int, user_id: Optional[int] = None, label: str = "Ingest key"
    ) -> Tuple[IngestKey, str, str]:
        """Issue a key. Returns (row, secret, forward address). The secret is not stored."""
        if not tenant_id:
            raise IngestKeyError("A workspace is required.")
        secret = _new_secret()
        row = IngestKey(
            tenant_id=tenant_id,
            label=(label or "Ingest key")[:120],
            prefix=secret[:PREFIX_LENGTH],
            key_hash=_hash(secret),
            created_by=user_id,
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row, secret, forward_address(secret)

    def list(self, tenant_id: int) -> List[IngestKey]:
        """The workspace's keys, newest first. The secret is not on the row."""
        return (
            self.db.query(IngestKey)
            .filter(IngestKey.tenant_id == tenant_id)
            .order_by(IngestKey.created_at.desc(), IngestKey.id.desc())
            .all()
        )

    def _get(self, tenant_id: int, key_id: int) -> IngestKey:
        row = (
            self.db.query(IngestKey)
            .filter(IngestKey.id == key_id, IngestKey.tenant_id == tenant_id)
            .first()
        )
        if row is None:
            raise IngestKeyNotFound("That key is not in this workspace.")
        return row

    def revoke(self, tenant_id: int, key_id: int) -> IngestKey:
        """Stop a key working. Revoking an already-revoked key keeps the first date."""
        row = self._get(tenant_id, key_id)
        if row.revoked_at is None:
            row.revoked_at = datetime.now(timezone.utc)
            self.db.commit()
            self.db.refresh(row)
        return row

    def rotate(
        self, tenant_id: int, key_id: int, user_id: Optional[int] = None
    ) -> Tuple[IngestKey, str, str]:
        """Issue a replacement and revoke the old key in one transaction."""
        old = self._get(tenant_id, key_id)
        secret = _new_secret()
        new_row = IngestKey(
            tenant_id=tenant_id,
            label=old.label,
            prefix=secret[:PREFIX_LENGTH],
            key_hash=_hash(secret),
            feed_url=old.feed_url,
            created_by=user_id,
            created_at=datetime.now(timezone.utc),
        )
        old.revoked_at = datetime.now(timezone.utc)
        self.db.add(new_row)
        self.db.commit()
        self.db.refresh(new_row)
        return new_row, secret, forward_address(secret)

    def set_feed(self, tenant_id: int, key_id: int, feed_url: Optional[str]) -> IngestKey:
        """Point the key at a calendar feed, or clear it by passing nothing."""
        row = self._get(tenant_id, key_id)
        if feed_url is not None:
            feed_url = feed_url.strip()
            if not feed_url.lower().startswith(("https://", "http://")):
                raise IngestKeyError("A feed URL must start with http:// or https://.")
            if len(feed_url) > 1000:
                raise IngestKeyError("That feed URL is too long.")
        row.feed_url = feed_url or None
        if not feed_url:
            row.feed_last_error = None
        self.db.commit()
        self.db.refresh(row)
        return row

    # --- checking --------------------------------------------------------

    def resolve(self, secret: Optional[str]) -> Optional[ResolvedKey]:
        """
        The workspace a secret belongs to, or None.

        Refuses a malformed secret, an unknown one, and a revoked one. The
        comparison is on hashes, in constant time. The caller must have opened a
        session that can read across workspaces (the tenant is what this lookup
        is trying to find); the route then confines the session to that tenant.
        """
        if not secret or not isinstance(secret, str):
            return None
        candidate = secret.strip()
        if not _SECRET_PATTERN.match(candidate):
            return None

        rows = (
            self.db.query(IngestKey)
            .filter(IngestKey.prefix == candidate[:PREFIX_LENGTH])
            .all()
        )
        wanted = _hash(candidate)
        for row in rows:
            if not hmac.compare_digest(row.key_hash, wanted):
                continue
            if row.revoked_at is not None:
                logger.warning("Refused a revoked ingest key %s.", row.prefix)
                return None
            row.last_used_at = datetime.now(timezone.utc)
            self.db.commit()
            return ResolvedKey(key_id=row.id, tenant_id=row.tenant_id, prefix=row.prefix)
        return None
