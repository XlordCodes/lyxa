# app/core/context.py
"""
Who and where the current request is, for the code that logs it.

One ContextVar per fact, set by the middleware and read by the log formatter and
the error handlers. A ContextVar rather than a module global because the worker
processes handle more than one request at a time: a global would put one
request's id on another request's log line.
"""

from contextvars import ContextVar
from typing import Optional

# Context variables to store state during a request lifecycle
request_id_ctx: ContextVar[Optional[str]] = ContextVar("request_id", default=None)
user_id_ctx: ContextVar[Optional[int]] = ContextVar("user_id", default=None)
tenant_id_ctx: ContextVar[Optional[int]] = ContextVar("tenant_id", default=None)

def get_request_id() -> Optional[str]:
    """The id this request's log lines carry, or None outside a request."""
    return request_id_ctx.get()

def set_request_id(request_id: str):
    """Put the request's id where the log formatter and the error handlers read it."""
    request_id_ctx.set(request_id)

def get_user_id() -> Optional[int]:
    """The signed-in user's id, or None before authentication and outside a request."""
    return user_id_ctx.get()

def set_user_id(user_id: int):
    """Put the signed-in user's id where the log formatter reads it."""
    user_id_ctx.set(user_id)

def get_tenant_id() -> Optional[int]:
    """The workspace the request belongs to, or None before it is known."""
    return tenant_id_ctx.get()

def set_tenant_id(tenant_id: int):
    """Put the request's workspace where the code that needs it can read it."""
    tenant_id_ctx.set(tenant_id)