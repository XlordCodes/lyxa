# app/schemas/portal.py
"""The shape a portal link comes back in."""

from pydantic import BaseModel


class PortalLinkOut(BaseModel):
    """A link to send the customer. It is signed, not stored."""

    url: str
