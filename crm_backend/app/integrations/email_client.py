# app/integrations/email_client.py
"""
Module: Resend Client
Context: Pod C - Integrations

The HTTP client for Resend, written against their API instead of the SDK.

Why not the SDK: `resend` 2.1.0 sends with no timeout at all, so a slow or
half-open connection to api.resend.com parks a Celery worker until the socket
gives up - the send path could hang for minutes with no error to retry on. The
SDK also keeps the API key in a module global that it reads while building the
request, which is why the service had to serialise sends behind a lock to stop
one workspace's key being used for another workspace's email.

This client takes the key per call, so no lock is needed, and it has a hard
timeout and exactly one retry. The call surface the service uses is unchanged:
`send_email(...)` returns the API's JSON body, which carries `id`.

Only the fields we actually send are implemented - `from`, `to`, `subject`,
`html`. No call site uses attachments, tags, headers or scheduled sends; if one
ever does, either add it here or keep the SDK for that call site rather than
growing this into a second SDK.
"""

import logging
from typing import Iterable, Optional, Union

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# A send is on the critical path of a Celery task, not of a user request, so 15
# seconds is generous for a single JSON POST. Two attempts at 15s plus backoff
# stays well inside the task's own time limits.
DEFAULT_TIMEOUT_SECONDS = 15.0

# One retry, for the failures that a retry can actually fix: the connection
# failed, the request timed out, Resend rate-limited us, or Resend had a server
# error. A 4xx is our mistake (bad key, bad address, malformed payload) and
# retrying it just repeats the same rejection.
DEFAULT_RETRIES = 1

# 429 and 5xx are worth another attempt; everything else below 400 succeeded.
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class ResendError(Exception):
    """Resend refused the message, or the API could not be reached."""

    def __init__(self, message: str, *, status_code: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class ResendConnectionError(ResendError, ConnectionError):
    """
    The API could not be reached or did not answer in time.

    Also a ConnectionError so that callers which already treat a transport
    failure as retryable keep working without knowing about this module.
    """


def _error_from_response(response: httpx.Response) -> ResendError:
    """The most useful message Resend gave us, without swallowing the body."""
    try:
        payload = response.json()
    except ValueError:
        payload = None
    detail = None
    if isinstance(payload, dict):
        detail = payload.get("message") or payload.get("name")
    if not detail:
        detail = response.text.strip()[:500] or response.reason_phrase
    return ResendError(
        f"Resend rejected the message ({response.status_code}): {detail}",
        status_code=response.status_code,
        body=response.text[:2000],
    )


def send_email(
    *,
    api_key: str,
    sender: str,
    to: Union[str, Iterable[str]],
    subject: str,
    html: str,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    retries: int = DEFAULT_RETRIES,
    extra_headers: Optional[dict] = None,
    attachments: Optional[list] = None,
) -> dict:
    """
    POST one email to Resend and return the API's response body.

    Raises ResendConnectionError when the API could not be reached, and
    ResendError when it answered with an error. Both after `retries` additional
    attempts for the failures a retry can fix.
    """
    recipients = [to] if isinstance(to, str) else list(to)
    payload = {"from": sender, "to": recipients, "subject": subject, "html": html}
    # Resend takes base64 content, one entry per file. Nothing is attached when
    # the list is empty, so a caller that has no document sends the same message
    # it always did.
    if attachments:
        payload["attachments"] = attachments
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    # Resend forwards these on the message itself: List-Unsubscribe and its
    # one-click companion are what a mailbox provider reads to offer "unsubscribe"
    # next to the sender's name, and a header is the only place it looks.
    for name, value in (extra_headers or {}).items():
        headers[name] = value
    url = f"{settings.RESEND_API_BASE_URL.rstrip('/')}/emails"

    attempts = max(0, retries) + 1
    last_error: ResendError | None = None

    for attempt in range(1, attempts + 1):
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException:
            last_error = ResendConnectionError(f"Resend did not answer within {timeout}s")
        except httpx.HTTPError as exc:
            last_error = ResendConnectionError(f"Resend could not be reached: {exc}")
        else:
            if response.status_code < 400:
                return response.json()
            error = _error_from_response(response)
            if response.status_code not in _RETRYABLE_STATUS_CODES:
                raise error
            last_error = error

        if attempt < attempts:
            logger.warning(
                "Resend attempt %s of %s failed, retrying: %s", attempt, attempts, last_error
            )

    assert last_error is not None  # attempts >= 1 and every path sets it
    logger.error("Resend send failed after %s attempt(s): %s", attempts, last_error)
    raise last_error
