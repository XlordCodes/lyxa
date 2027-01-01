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

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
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

    #: Whether the round robin covers this person. An admin's decision, made once:
    #: somebody who never carries leads is left out and stops being dealt any.
    in_lead_pool = Column(Boolean, nullable=False, server_default=text("true"), default=True)

    #: Whether they can take one right now: "available" or "away". A temporary
    #: state the person sets themselves (an admin can set it for them), so being
    #: on leave does not mean an admin has to edit the rule twice a year.
    assignment_status = Column(String(16), nullable=False, server_default="available", default="available")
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

class SignupChallenge(Base):
    """
    One signup challenge: a question a person answered, and whether it is spent.

    Kept in the database rather than the cache on purpose. Signup is the route
    that makes a workspace from nothing, so it has to work whenever the database
    does - and the deployment that runs this app does not always have a cache
    (the hosted harness does not, and it is not the only one). A challenge in the
    cache meant signup answered 503 wherever the cache was missing.

    Single use is enforced by the database: ``used_at`` is set by the same UPDATE
    that reads the answer back, so two requests carrying one challenge cannot
    both find it unused.
    """

    __tablename__ = "signup_challenges"

    #: The id handed to the caller. Random, so it names nothing and guesses nothing.
    id = Column(String(64), primary_key=True)
    #: sha256 of the id and the answer together, so the row alone does not give it away.
    answer_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Indexed because the sweeper reads by expiry: an unused challenge past its
    # window is worth nothing and should be cheap to find.
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    used_at = Column(DateTime(timezone=True), nullable=True)
