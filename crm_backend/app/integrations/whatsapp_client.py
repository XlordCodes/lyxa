# app/integrations/whatsapp_client.py
"""
Module: WhatsApp Client
Context: Pod C - Integrations

Unified client for interacting with the WhatsApp Cloud API.
Provides both Synchronous (for Celery) and Asynchronous (for FastAPI) methods.

Three things this client owns, because they are properties of the provider and
not of any one caller:

- **Rate limiting.** Meta answers a burst with 429 and a Retry-After header.
  Retrying through that answer without reading the header is how a workspace
  gets its number throttled harder, so the wait comes from the header when it is
  there, and backs off exponentially when it is not. Bounded attempts either way.
- **Meta's error text.** A refusal from Meta carries a code and a sentence a
  person can act on ("template does not exist", "outside the 24 hour window").
  That sentence is kept on ``WhatsAppAPIError`` instead of being flattened into
  an HTTP status the caller has to guess about.
- **Nothing else.** The 24-hour customer service window is enforced in the send
  routes, where the workspace's own history is available; this client only
  speaks to Meta.
"""

import asyncio
import logging
import time
from typing import Any, Optional

import httpx
import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from app.core.config import settings

from app.core.phones import wa_recipient

logger = logging.getLogger(__name__)

#: How many times one call may be attempted when Meta says 429.
MAX_ATTEMPTS = 3

#: A Retry-After longer than this is not worth holding a worker for; the caller
#: gets the error instead, and the retry queue owns the wait.
MAX_RETRY_WAIT_SECONDS = 30

#: Meta's Graph API version. One place, so a bump is one edit.
GRAPH_VERSION = "v17.0"


class MediaTooLarge(Exception):
    """The file is bigger than this product keeps, and was not read any further.

    Raised from the download itself rather than only from the metadata, because
    the size Meta reports and the bytes it serves are two different claims.
    """

    def __init__(self, size: int):
        super().__init__(f"the file is at least {size} bytes")
        self.size = size


class WhatsAppAPIError(Exception):
    """
    Meta refused the call, or could not be reached in a way worth reporting.

    ``code`` and ``message`` are Meta's own; ``status_code`` is what the provider
    answered with, or None when the call never completed.
    """

    def __init__(
        self,
        message: str,
        code: Optional[int] = None,
        status_code: Optional[int] = None,
        retry_after: Optional[float] = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.retry_after = retry_after


def retry_after_seconds(headers: Any, attempt: int) -> float:
    """
    How long to wait before the next attempt.

    The header wins when Meta sends one, because it is Meta's own answer about
    its own rate limit. Without it, exponential backoff: 2s, then 4s.
    """
    raw = None
    try:
        raw = headers.get("Retry-After") if headers is not None else None
    except Exception:  # a Mock, a list, anything that is not a mapping
        raw = None

    if raw is not None:
        try:
            return max(0.0, min(float(raw), MAX_RETRY_WAIT_SECONDS))
        except (TypeError, ValueError):
            pass

    return float(min(2 ** attempt, MAX_RETRY_WAIT_SECONDS))


def _meta_error(payload: Any, status_code: Optional[int]) -> WhatsAppAPIError:
    """Read Meta's error envelope into an exception."""
    error = {}
    if isinstance(payload, dict):
        error = payload.get("error") or {}
    if not isinstance(error, dict):
        error = {}

    message = (
        error.get("error_user_msg")
        or error.get("message")
        or f"WhatsApp answered {status_code}."
    )
    code = error.get("code")
    try:
        code = int(code) if code is not None else None
    except (TypeError, ValueError):
        code = None
    return WhatsAppAPIError(message=str(message), code=code, status_code=status_code)


class WhatsAppClient:
    """
    Wrapper for WhatsApp Cloud API.
    """

    #: Patched in tests so a backoff does not cost the suite real seconds.
    _sleep = staticmethod(time.sleep)
    _async_sleep = staticmethod(asyncio.sleep)

    def __init__(self):
        # We no longer load global credentials in init for BYON support.
        pass

    def _get_base_url(self, phone_number_id: str) -> str:
        # The host is a setting so the send path can be pointed at a stub in
        # tests and staging. Production leaves it at Meta's.
        return f"{settings.WHATSAPP_GRAPH_BASE_URL}/{GRAPH_VERSION}/{phone_number_id}/messages"

    def _get_media_url(self, phone_number_id: str) -> str:
        """Where a file is uploaded before it can be sent as a document."""
        return f"{settings.WHATSAPP_GRAPH_BASE_URL}/{GRAPH_VERSION}/{phone_number_id}/media"

    def _get_waba_url(self, waba_id: str) -> str:
        return f"{settings.WHATSAPP_GRAPH_BASE_URL}/{GRAPH_VERSION}/{waba_id}/message_templates"

    def _get_headers(self, access_token: str) -> dict:
        return {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json"
        }

    def _build_payload(self, to_number: str, template_name: str, language: str, components: list):
        """Helper to construct the JSON payload for a template message."""
        template_components = []
        if components:
            template_components = [
                {
                    "type": "body",
                    "parameters": [{"type": "text", "text": str(c)} for c in components]
                }
            ]

        return {
            "messaging_product": "whatsapp",
            # Meta wants digits: the stored form carries a plus, and a "to" with
            # one is refused with a 400 before the message is considered.
            "to": wa_recipient(to_number),
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language},
                "components": template_components
            }
        }

    # --- the two transports -------------------------------------------------

    def _post_sync(self, url: str, access_token: str, payload: dict, describe: str) -> dict:
        """
        One outbound POST, with Meta's 429 handled and Meta's refusals kept.

        Network failures still raise requests' own exceptions, which is what the
        tenacity decorators on the public methods retry.
        """
        attempt = 0
        while True:
            attempt += 1
            response = requests.post(
                url,
                headers=self._get_headers(access_token),
                json=payload,
                timeout=10,
            )

            if response.status_code == 429 and attempt < MAX_ATTEMPTS:
                delay = retry_after_seconds(response.headers, attempt)
                logger.warning(
                    "WhatsApp rate limited %s (attempt %s of %s); waiting %.1fs",
                    describe, attempt, MAX_ATTEMPTS, delay,
                )
                self._sleep(delay)
                continue

            if response.status_code >= 400:
                try:
                    body = response.json()
                except Exception:
                    body = None
                raise _meta_error(body, response.status_code)

            return response.json()

    async def _request_json(
        self,
        method: str,
        url: str,
        access_token: str,
        payload: Optional[dict] = None,
        params: Optional[dict] = None,
        describe: str = "WhatsApp call",
    ) -> dict:
        """One outbound call for the async surface: 429 aware, Meta errors kept."""
        attempt = 0
        while True:
            attempt += 1
            async with httpx.AsyncClient() as client:
                # post/get rather than the generic request(): the send path's
                # tests replace this client and assert on the POST it makes.
                # Only a POST carries a body: httpx's get() has no json argument,
                # so passing one unconditionally made every GET - the template
                # list, the media lookup - fail with a TypeError before it left
                # the process.
                if method.upper() == "POST":
                    response = await client.post(
                        url,
                        headers=self._get_headers(access_token),
                        json=payload,
                        params=params,
                        timeout=15,
                    )
                else:
                    response = await client.get(
                        url,
                        headers=self._get_headers(access_token),
                        params=params,
                        timeout=15,
                    )

            if response.status_code == 429 and attempt < MAX_ATTEMPTS:
                delay = retry_after_seconds(response.headers, attempt)
                logger.warning(
                    "WhatsApp rate limited %s (attempt %s of %s); waiting %.1fs",
                    describe, attempt, MAX_ATTEMPTS, delay,
                )
                await self._async_sleep(delay)
                continue

            if response.status_code >= 400:
                try:
                    body = response.json()
                except Exception:
                    body = None
                raise _meta_error(body, response.status_code)

            return response.json()

    # --- sends --------------------------------------------------------------

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(requests.exceptions.RequestException)
    )
    def send_template_sync(self, phone_number_id: str, access_token: str, to_number: str, template_name: str, language: str = "en_US", components: list = None):
        """
        Synchronous Send - Optimized for Celery Workers.
        """
        payload = self._build_payload(to_number, template_name, language, components)
        try:
            return self._post_sync(
                self._get_base_url(phone_number_id), access_token, payload, f"template to {to_number}"
            )
        except requests.exceptions.RequestException as e:
            logger.error(f"WhatsApp Sync Send Failed to {to_number}: {e}")
            raise

    async def send_template_async(self, phone_number_id: str, access_token: str, to_number: str, template_name: str, language: str = "en_US", components: list = None):
        """
        Asynchronous Send - Optimized for FastAPI Endpoints.
        """
        payload = self._build_payload(to_number, template_name, language, components)
        return await self._request_json(
            "POST",
            self._get_base_url(phone_number_id),
            access_token,
            payload=payload,
            describe=f"template to {to_number}",
        )

    async def send_text_message(self, phone_number_id: str, access_token: str, to_phone: str, message: str):
        """
        Sends a free-form text message via WhatsApp Cloud API.

        Only legal inside the 24-hour customer service window; the send route
        checks the workspace's history before calling this.
        """
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            # Digits only: see wa_recipient.
            "to": wa_recipient(to_phone),
            "type": "text",
            "text": {
                "preview_url": False,
                "body": message
            }
        }
        return await self._request_json(
            "POST",
            self._get_base_url(phone_number_id),
            access_token,
            payload=payload,
            describe=f"text to {to_phone}",
        )

    async def upload_media(
        self,
        phone_number_id: str,
        access_token: str,
        filename: str,
        mime_type: str,
        content: bytes,
    ) -> str:
        """
        Upload a file and return the id Meta gives it.

        A document is sent by id rather than by link because the file is the
        workspace's own invoice: a link would have to be public, and this one is
        not. The upload is multipart, so it does not go through
        ``_request_json``; the 429 handling and Meta's error text are the same.
        """
        url = self._get_media_url(phone_number_id)
        attempt = 0
        while True:
            attempt += 1
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {access_token}"},
                    data={"messaging_product": "whatsapp", "type": mime_type},
                    files={"file": (filename, content, mime_type)},
                    timeout=60,
                )

            if response.status_code == 429 and attempt < MAX_ATTEMPTS:
                delay = retry_after_seconds(response.headers, attempt)
                logger.warning(
                    "WhatsApp rate limited media upload (attempt %s of %s); waiting %.1fs",
                    attempt, MAX_ATTEMPTS, delay,
                )
                await self._async_sleep(delay)
                continue

            if response.status_code >= 400:
                try:
                    body = response.json()
                except Exception:
                    body = None
                raise _meta_error(body, response.status_code)

            return str(response.json().get("id") or "")

    async def send_document_message(
        self,
        phone_number_id: str,
        access_token: str,
        to_phone: str,
        media_id: str,
        filename: str,
        caption: Optional[str] = None,
    ):
        """
        Send an uploaded file as a document.

        ``filename`` is what the customer sees in the chat, so it is the display
        name and never the name on our disk.
        """
        document: dict = {"id": media_id, "filename": filename}
        if caption:
            document["caption"] = caption
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            # Digits only: see wa_recipient.
            "to": wa_recipient(to_phone),
            "type": "document",
            "document": document,
        }
        return await self._request_json(
            "POST",
            self._get_base_url(phone_number_id),
            access_token,
            payload=payload,
            describe=f"document to {to_phone}",
        )

    # --- templates ----------------------------------------------------------

    async def create_template(
        self,
        waba_id: str,
        access_token: str,
        name: str,
        language: str,
        category: str,
        components: list,
    ) -> dict:
        """Submit a template for review. Meta answers with its id and status."""
        return await self._request_json(
            "POST",
            self._get_waba_url(waba_id),
            access_token,
            payload={
                "name": name,
                "language": language,
                "category": category,
                "components": components,
            },
            describe=f"template {name}",
        )

    # --- inbound media ------------------------------------------------------

    def get_media_metadata(self, access_token: str, media_id: str) -> dict:
        """
        What the provider holds for one media id, and where to fetch it.

        Two steps, not one: this answers with a URL that is good for five
        minutes, and the URL is useless without the bearer token, so a plain GET
        of it from anywhere else is refused. Both facts are why the fetch has to
        happen on arrival, in a worker, and not when somebody opens the thread.
        """
        url = f"{settings.WHATSAPP_GRAPH_BASE_URL}/{GRAPH_VERSION}/{media_id}"
        try:
            response = requests.get(url, headers=self._get_headers(access_token), timeout=15)
        except requests.RequestException as exc:
            raise WhatsAppAPIError(f"could not reach WhatsApp for the file: {exc}") from exc

        if response.status_code >= 400:
            try:
                body = response.json()
            except Exception:
                body = None
            raise _meta_error(body, response.status_code)

        try:
            return response.json()
        except Exception as exc:
            raise WhatsAppAPIError(
                "WhatsApp answered with something that was not the file's details."
            ) from exc

    def download_media(
        self, access_token: str, url: str, max_bytes: int
    ) -> tuple[bytes, Optional[str]]:
        """
        The bytes, read in chunks and abandoned past the cap.

        Read with the token: the URL is not public. Stopped at ``max_bytes``
        rather than fetched and measured afterwards, so a customer who sends a
        200 MB video does not put it in the worker's memory on the way to being
        refused.
        """
        try:
            response = requests.get(
                url,
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=30,
                stream=True,
            )
        except requests.RequestException as exc:
            raise WhatsAppAPIError(f"could not download the file: {exc}") from exc

        if response.status_code >= 400:
            try:
                body = response.json()
            except Exception:
                body = None
            raise _meta_error(body, response.status_code)

        content_type = response.headers.get("Content-Type")
        chunks = []
        total = 0
        try:
            for chunk in response.iter_content(64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise MediaTooLarge(total)
                chunks.append(chunk)
        finally:
            response.close()

        return b"".join(chunks), content_type

    async def list_templates(self, waba_id: str, access_token: str) -> dict:
        """This business account's templates, with their status and rejection reason."""
        return await self._request_json(
            "GET",
            self._get_waba_url(waba_id),
            access_token,
            params={
                "fields": "id,name,language,status,category,rejected_reason",
                "limit": 200,
            },
            describe="template list",
        )


# Global instance for ease of import
whatsapp_client = WhatsAppClient()
