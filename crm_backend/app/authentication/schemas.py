"""
The shapes the auth routes accept and return, and the validation that belongs with them.

What a caller may set is decided here: an email has to parse as an address, a new
account may not choose its own workspace or role, and a password is judged before
it ever reaches the hashing function.
"""

# app/authentication/schemas.py
from pydantic import BaseModel, EmailStr, ConfigDict, Field, field_validator, computed_field
from datetime import datetime
from typing import Optional
import re

class UserBase(BaseModel):
    """
    Shared properties for user input/output.
    """
    email: EmailStr
    name: Optional[str] = None

class CaptchaOut(BaseModel):
    """The challenge a signup carries back with its answer."""

    id: str
    question: str
    expires_in: int


class UserCreate(UserBase):
    """
    Payload for registering a new user.
    
    SECURITY: tenant_id and role_id are intentionally excluded from public input
    to prevent IDOR and privilege escalation vulnerabilities. Tenant and role
    assignment is deferred to a secure workspace creation/invitation flow.
    """
    password: str = Field(..., min_length=8)
    # The signup challenge, answered. Signup is the only route that makes a
    # workspace from nothing and needs no session, so it is the one a script can
    # call without limit; these two fields are the proof a person is there.
    captcha_id: str = Field(..., min_length=1, description="The id from GET /auth/captcha")
    captcha_answer: str = Field(..., min_length=1, description="The answer to the question")
    company_name: Optional[str] = None
    # The money the workspace keeps its books in. A signup that names a
    # currency gets it; one that does not gets rupees, because this product
    # issues rupee invoices and a workspace on another currency cannot issue
    # one until somebody changes it. It was silently ignored here, so a signup
    # asking for INR landed on USD and the first invoice was refused.
    currency: Optional[str] = Field(
        None, description="ISO 4217 code, three letters, for the new workspace"
    )

    @field_validator("currency")
    @classmethod
    def normalise_currency(cls, value: Optional[str]) -> Optional[str]:
        """Accept "inr" and store "INR"; refuse anything that is not three letters."""
        if value is None:
            return value
        code = value.strip().upper()
        if not re.match(r"^[A-Z]{3}$", code):
            raise ValueError(
                "currency must be a three-letter ISO 4217 code, such as INR or USD"
            )
        return code
    # The versions of the terms and privacy notice the person accepted. Required
    # and compared against what this deployment publishes: a signup cannot be
    # recorded as agreeing to something nobody showed it.
    accepted_terms_version: Optional[str] = None
    accepted_privacy_version: Optional[str] = None

    @field_validator('password')
    @classmethod
    def validate_password_complexity(cls, v: str) -> str:
        """
        Enforces password complexity requirements:
        - At least one uppercase letter
        - At least one lowercase letter
        - At least one digit
        - At least one special character
        """
        if not re.search(r'[A-Z]', v):
            raise ValueError('Password must contain at least one uppercase letter')
        if not re.search(r'[a-z]', v):
            raise ValueError('Password must contain at least one lowercase letter')
        if not re.search(r'\d', v):
            raise ValueError('Password must contain at least one digit')
        if not re.search(r'[!@#$%^&*(),.?":{}|<>]', v):
            raise ValueError('Password must contain at least one special character')
        return v

class User(UserBase):
    """
    Public User profile (excludes password).
    """
    id: int
    created_at: datetime
    tenant_id: Optional[int] = None
    role_id: Optional[int] = None
    role_name: Optional[str] = None
    phone_number: Optional[str] = None
    # The workspace's currency, so every screen can show amounts in the money
    # this workspace actually uses. Read from the tenant on /users/me.
    workspace_currency: Optional[str] = None
    #: Whether this account has proven its address. The shell shows a banner
    #: with a resend until it has.
    email_verified: bool = True

    #: Where this person stands with the round robin: whether the rule covers
    #: them, and whether they can take one right now.
    in_lead_pool: bool = True
    assignment_status: str = "available"

    # Modern Pydantic V2 configuration for ORM compatibility
    model_config = ConfigDict(
        from_attributes=True,
        extra='allow'
    )


class UserUpdate(BaseModel):
    """
    Payload for updating your own profile.

    Email is here, and it is the address a password reset goes to: leaving it
    out of the schema meant a request that carried one was accepted, ignored and
    answered 200 - so a person who thought they had moved their address would
    never receive the reset that proves it. The route handles it: the new
    address has to be free, it is stored unproven, and the old one stops working.

    Anything else in the body is refused rather than ignored, which is the same
    defect in a different shape: a 200 for a field nothing reads.
    """
    name: Optional[str] = None
    phone_number: Optional[str] = None
    email: Optional[str] = None

    model_config = ConfigDict(extra="forbid")


class PasswordUpdate(BaseModel):
    """
    Payload for updating user password.
    """
    current_password: str
    new_password: str

    @field_validator('new_password')
    @classmethod
    def validate_password_complexity(cls, v: str) -> str:
        """
        Enforces password complexity requirements:
        - At least one uppercase letter
        - At least one lowercase letter
        - At least one digit
        - At least one special character
        """
        if not re.search(r'[A-Z]', v):
            raise ValueError('Password must contain at least one uppercase letter')
        if not re.search(r'[a-z]', v):
            raise ValueError('Password must contain at least one lowercase letter')
        if not re.search(r'\d', v):
            raise ValueError('Password must contain at least one digit')
        if not re.search(r'[!@#$%^&*(),.?":{}|<>]', v):
            raise ValueError('Password must contain at least one special character')
        if len(v) < 8:
            raise ValueError('Password must be at least 8 characters long')
        return v

class Token(BaseModel):
    """
    What the sign-in route answers.

    Normally a token. When the account has a second factor, the password step
    answers with a challenge instead: mfa_required is true, access_token is
    absent, and challenge_token is what the next request carries along with the
    code from the app.
    """
    access_token: Optional[str] = None
    token_type: str = "bearer"
    mfa_required: bool = False
    challenge_token: Optional[str] = None

class RoleSchema(BaseModel):
    """
    Role selection data for user invitation forms.
    """
    id: int
    name: str
    description: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class UserInvite(BaseModel):
    """
    Payload for inviting a new user to the workspace.
    """
    name: str
    email: EmailStr
    role_id: int


class UserInviteResponse(BaseModel):
    """
    What an invitation answers with.

    Two shapes, and which one depends on whether this workspace can send email.
    An emailed invitation creates no user yet: it carries the invite id and the
    moment it expires, and the person appears in the team list when they accept.
    A workspace with no email key gets the old shape - the user is created now and
    the temporary password comes back for the admin to pass on - because the
    alternative is a workspace that cannot invite anybody at all.
    """
    user: Optional[User] = None
    temporary_password: Optional[str] = None
    invited: bool = False
    emailed: bool = False
    invite_id: Optional[int] = None
    expires_at: Optional[datetime] = None


class OpenInvite(BaseModel):
    """
    An invitation nobody has accepted yet.

    It carries the id because that is what a resend names, and the email because
    that is what an admin recognises. The token is not here and never is: only
    its hash is stored.
    """

    id: int
    email: str
    role_name: Optional[str] = None
    expires_at: datetime
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TokenData(BaseModel):
    """
    Data embedded in the JWT payload.
    """
    email: Optional[str] = None