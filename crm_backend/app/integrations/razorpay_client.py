# app/integrations/razorpay_client.py
"""
The HTTP client for Razorpay, written against the API instead of their SDK.

Why not the SDK: the same reason as the Resend client next door. An SDK keeps the
key in a module global, so one workspace's key can end up on another workspace's
request, and it owns its own timeouts. Here the key is passed per call, the
timeout is explicit, and there is exactly one retry on the failures a retry can
fix.

Only the two calls this product needs are implemented: create an order, and fetch
a payment. The webhook is verified locally with the workspace's webhook secret,
which needs no call at all.
"""

import logging
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

API_BASE = "https://api.razorpay.com/v1"
DEFAULT_TIMEOUT_SECONDS = 15.0

#: 429 and 5xx are worth another attempt; a 4xx is our mistake.
_RETRYABLE = frozenset({429, 500, 502, 503, 504})


class RazorpayError(Exception):
    """Razorpay refused the request, or could not be reached."""

    def __init__(self, message: str, *, status_code: Optional[int] = None, body: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


def _request(
    method: str,
    path: str,
    *,
    key_id: str,
    key_secret: str,
    json_body: Optional[dict] = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict:
    url = f"{API_BASE}{path}"
    last_error: Optional[Exception] = None
    for attempt in (1, 2):
        try:
            response = httpx.request(
                method,
                url,
                json=json_body,
                auth=(key_id, key_secret),
                timeout=timeout,
                headers={"Content-Type": "application/json"},
            )
        except httpx.HTTPError as exc:
            last_error = exc
            if attempt == 1:
                continue
            raise RazorpayError("Razorpay could not be reached.") from exc

        if response.status_code in _RETRYABLE and attempt == 1:
            last_error = RazorpayError(
                "Razorpay is having trouble.", status_code=response.status_code, body=response.text
            )
            continue
        if response.status_code >= 400:
            raise RazorpayError(
                "Razorpay refused the request.",
                status_code=response.status_code,
                body=response.text,
            )
        return response.json()

    raise RazorpayError(str(last_error) if last_error else "Razorpay could not be reached.")


def create_order(
    *, key_id: str, key_secret: str, amount_paise: int, receipt: str, notes: dict
) -> dict:
    """
    An order for one invoice, in paise.

    Razorpay takes the smallest unit as an integer, which is why the caller does
    the conversion from rupees: rounding belongs where the amount came from, not
    inside an HTTP client.
    """
    return _request(
        "POST",
        "/orders",
        key_id=key_id,
        key_secret=key_secret,
        json_body={
            "amount": amount_paise,
            "currency": "INR",
            "receipt": receipt,
            "notes": notes,
        },
    )


def fetch_payment(*, key_id: str, key_secret: str, payment_id: str) -> dict:
    """One payment as Razorpay has it, for confirming what a webhook claims about money."""
    return _request("GET", f"/payments/{payment_id}", key_id=key_id, key_secret=key_secret)
