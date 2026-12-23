# app/models/auth.py
"""
Module: Authentication Models
Context: Pod A - Identity & Access Management

Defines:
- User: The authenticated entity.
- Role: RBAC definitions (Scoped per Tenant).

Security Note:
- User emails are globally unique to simplify the login process (1 User = 1 Identity).
- Roles are scoped to Tenants to allow custom permission sets per organization.
"""

from sqlalchemy import func, BigInteger, Column, Index, Integer, String, Text, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
from app.database import Base

class Role(Base):
    """
    Defines user roles for RBAC (e.g., Admin, Manager, Staff).
    Scoped to a specific Tenant to allow for custom roles.
    """
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True, index=True)
    # Nullable on purpose: these are the global role definitions, seeded once
    # and shared by every workspace. Tenant-specific roles carry their tenant.
    tenant_id = Column(Integer, index=True, nullable=True)
    
    name = Column(String, nullable=False) 
    description = Column(String, nullable=True) 

    users = relationship("User", back_populates="role")

    __table_args__ = (
        UniqueConstraint('tenant_id', 'name', name='uq_role_tenant_name'),
    )


class User(Base):
    """
    Represents an authenticated system user.
    """
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=True)
    phone_number = Column(String, nullable=True)
    
    # Global Uniqueness on Email simplifies the Login flow (No need to ask "Which Workspace?").
    # Declared lowercased as well: email is case-insensitive in the world, and a
    # unique index on lower(email) is what stops Admin@ and admin@ being two
    # accounts for one mailbox. The plain unique index stays because existing
    # lookups use it.
    email = Column(String, unique=True, index=True, nullable=False)

    __table_args__ = (
        Index("ix_users_email_lower", func.lower(email), unique=True),
    )
    hashed_password = Column(String, nullable=False)

    # The version a token was minted against. Bumping it makes every token issued
    # before the bump stale: a role change, a password change or a removal takes
    # effect on the next request instead of when the token happens to expire.
    token_version = Column(Integer, nullable=False, server_default="0", default=0)

    #: When the address was proven to belong to this person. Null means it was
    #: never proven; accounts that existed before this column did are marked at
    #: their creation time by the migration.
    email_verified_at = Column(DateTime(timezone=True), nullable=True)

    #: The second factor: the encrypted TOTP secret, when it was turned on, and
    #: the last step a code was accepted for (so a code cannot be replayed).
    mfa_secret_encrypted = Column(Text, nullable=True)
    mfa_enabled_at = Column(DateTime(timezone=True), nullable=True)
    mfa_last_step = Column(BigInteger, nullable=True)
    
    # RBAC & Multi-Tenancy
    role_id = Column(Integer, ForeignKey("roles.id"), nullable=True)
    # Every account belongs to exactly one workspace: it is the boundary every
    # query and every RLS policy is scoped by.
    tenant_id = Column(Integer, index=True, nullable=False)

    created_at = Column(
        DateTime(timezone=True), 
        default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    role = relationship("Role", back_populates="users")
    
    # No cascade: a contact belongs to the business, not to the person who
    # entered it. The foreign key is ON DELETE SET NULL, and the ORM must not
    # delete the row behind the database's back - which is what
    # "all, delete-orphan" did: removing a member took their customers with them.
    contacts = relationship("app.models.crm.Contact", back_populates="owner")