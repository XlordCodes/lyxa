# app/tasks/activity_tasks.py
"""
Module: Activity Tasks
Context: Pod C - AI Access.

The calendar half of capture: poll each workspace's secret feed URL and store
the events it carries.

The feed URL is supplied by an admin for one workspace, which makes it a URL the
server will fetch on request - so it is treated as untrusted input, not as
configuration:

- http and https only, no other scheme.
- Redirects are not followed. A redirect is how a public URL becomes an internal
  one after the check has already passed.
- The host is resolved and refused if it lands on a loopback, private, link-local
  or otherwise non-public address, which is what stops the feed from being used
  to read the machine the worker runs on.
- The connection is then made to the address that was checked, not to the name.
  Handing the URL to an HTTP client would resolve it a second time, and a host
  that answers the first lookup with a public address and the second with an
  internal one is the whole of a DNS-rebinding attack: every check about the name
  passes and the request lands on 127.0.0.1. Connecting to the checked address
  means a second, different answer cannot move the connection, so the request is
  refused before it is made rather than after.
- A size cap and a timeout, so a slow or endless feed cannot hold the worker.

A failure is recorded on the key and the poll moves on. One broken feed must not
stop every other workspace's.
"""

import http.client
import ipaddress
import logging
from dataclasses import dataclass
import socket
import ssl
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.core.celery_app import celery_app
from app.database import worker_session
from app.models.activity import Activity
from app.models.ingest_key import IngestKey
from app.services.activity_parsers import parse_ics
from app.services.activity_service import ActivityError, ActivityService

logger = logging.getLogger(__name__)

MAX_FEED_BYTES = 1_000_000
FEED_TIMEOUT_SECONDS = 10


class FeedRefused(ValueError):
    """A feed URL the worker will not fetch."""


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def _public_address(host: str) -> str:
    """
    The address to connect to for this host, refusing the name if any answer is private.

    Every answer is checked, not only the one that will be used: a host that
    answers with both a public and a private address is a host trying to get one
    of them used, and which one the resolver happens to list first is not a
    decision worth leaving to chance.
    """
    try:
        answers = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise FeedRefused("That feed host does not resolve.") from exc
    addresses = [info[4][0] for info in answers]
    if not addresses:
        raise FeedRefused("That feed host does not resolve.")
    for address in addresses:
        if not _is_public(address):
            raise FeedRefused("That feed host is not a public address.")
    return addresses[0]


def _assert_public_url(url: str) -> tuple:
    """
    Refuse anything that is not a public http(s) endpoint, and say what to connect to.

    Returns the host to speak for, the address to connect to, the port and whether
    the connection carries TLS. The address is returned rather than looked up again
    later, so the check and the connection cannot disagree about which machine this
    is.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise FeedRefused("A feed URL must be http or https.")
    host = parsed.hostname
    if not host:
        raise FeedRefused("That feed URL has no host.")
    secure = parsed.scheme == "https"
    port = parsed.port or (443 if secure else 80)
    return host, _public_address(host), port, secure


def _connect(host: str, address: str, port: int, timeout: float, secure: bool):
    """
    A socket to ``address``, carrying TLS for ``host`` when ``secure``.

    The address and the name are separate arguments on purpose: the socket goes to
    the address that was checked, and the certificate is still checked against the
    name in the URL. A helper that took only the host would have to resolve it
    again, which is the hole this exists to close.
    """
    sock = socket.create_connection((address, port), timeout)
    if not secure:
        return sock
    try:
        return ssl.create_default_context().wrap_socket(sock, server_hostname=host)
    except Exception:
        sock.close()
        raise


def _fetch(url: str, connect=_connect) -> str:
    """
    The feed at this URL, or a refusal.

    The request goes to the resolved address over a socket opened here, so the name
    is never resolved twice and a rebinding host cannot move the connection after it
    has been checked. Redirects are not followed: this reads the status and refuses
    anything that is not 200, which a 3xx is.
    """
    host, address, port, secure = _assert_public_url(url)
    parsed = urlparse(url)

    # The socket goes to the address that was checked. There is no second lookup to
    # disagree with it, which is why the old read-the-peer check is gone: it existed
    # because the HTTP client resolved the name again, and with one resolution there
    # is nothing left to compare.
    sock = connect(host, address, port, FEED_TIMEOUT_SECONDS, secure)
    try:
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        sock.sendall(
            (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host}\r\n"
                "Accept: text/calendar\r\n"
                "User-Agent: lyxa-calendar-feed\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii", "replace")
        )
        response = http.client.HTTPResponse(sock)
        response.begin()
        if response.status != 200:
            raise FeedRefused(f"The feed answered {response.status}.")
        content = response.read(MAX_FEED_BYTES + 1)
    finally:
        sock.close()
    if len(content) > MAX_FEED_BYTES:
        raise FeedRefused("That feed is too large to ingest.")
    return content.decode("utf-8", "replace")


def poll_one(session: Session, key: IngestKey, fetch=_fetch) -> int:
    """Poll one key's feed. Returns how many events were stored."""
    stored = 0
    try:
        text = fetch(key.feed_url)
        events = parse_ics(text)
        service = ActivityService(session)
        for event in events:
            _, created = service.capture(
                tenant_id=key.tenant_id,
                channel=event["channel"],
                body=event["body"],
                occurred_at=event.get("occurred_at"),
                direction=event.get("direction", "internal"),
                subject=event.get("subject"),
                participants=event.get("participants"),
                thread_key=event.get("thread_key"),
                external_id=event.get("external_id"),
            )
            stored += 1 if created else 0
        key.feed_last_polled_at = datetime.now(timezone.utc)
        key.feed_last_error = None
    except (FeedRefused, ActivityError, ValueError) as exc:
        key.feed_last_error = str(exc)[:300]
        logger.warning("Calendar feed for key %s failed: %s", key.prefix, exc)
    except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
        # A refused connection, a timeout or a reply that is not HTTP. Recorded on
        # the key rather than raised, so one broken feed does not stop the poll.
        key.feed_last_error = f"The feed could not be reached ({type(exc).__name__})."[:300]
        logger.warning("Calendar feed for key %s could not be reached.", key.prefix)
    session.commit()
    return stored


@dataclass
class Embedded:
    """What a batch did: how many rows got a vector, and how many could not."""

    embedded: int = 0
    skipped: int = 0


def embed_missing(session: Session, tenant_id: int, limit: int = 50, embed=None) -> Embedded:
    """
    Embed sources that have no vector from the active model yet.

    Retrieval can only rank what has a vector, so this is what turns a newly
    captured email into something a meaning-based question can find. It runs in
    batches and never in the request that captured the message: a slow provider
    must not make an ingest slow or fail.

    "From the active model" is the important part. Each row is stamped with the
    model that made it, so switching embedders - a key appears, a key is removed,
    a provider starts failing - re-embeds the sources that are still on the old
    model, one batch at a time. A source the batch has not reached yet keeps its
    old vector, which is not eligible for a query embedded by the new model, so
    nothing is ever compared across two vector spaces.
    """
    from app.models.chat import ChatMessage
    from app.models.embedding import SOURCE_ACTIVITY, SOURCE_CHAT_MESSAGE, Embedding
    from app.services.embedding_service import EmbeddingService, active_model, dims_for

    service = EmbeddingService(session)
    model = active_model()
    embed = embed or (lambda text: service.embed_one(text, tenant_id=tenant_id))

    def _vector(text: str):
        """A vector plus the model behind it, whichever way it was produced."""
        made = embed(text)
        if isinstance(made, tuple):
            return made
        return made, model, dims_for(model)

    embedded = skipped = 0

    def _pending(query_model, source_type):
        known = {
            row[0]
            for row in session.query(Embedding.source_id)
            .filter(
                Embedding.tenant_id == tenant_id,
                Embedding.source_type == source_type,
                Embedding.model == query_model,
            )
            .all()
        }
        return known

    known_activities = _pending(model, SOURCE_ACTIVITY)
    activity_query = session.query(Activity).filter(Activity.tenant_id == tenant_id)
    if known_activities:
        activity_query = activity_query.filter(~Activity.id.in_(known_activities))
    for activity in activity_query.order_by(Activity.id).limit(limit).all():
        try:
            vector, made_model, made_dims = _vector(activity.body or activity.subject or "")
        except Exception as exc:
            # Skipped, not fatal to the batch. A row whose text cannot be
            # embedded used to break the loop, so every row behind it in this
            # workspace waited for ever and the task still reported a number
            # that looked fine.
            logger.warning("Embedding an activity failed: %s", type(exc).__name__)
            skipped += 1
            continue
        service.store_source_embedding(
            tenant_id=tenant_id,
            source_type=SOURCE_ACTIVITY,
            source_id=activity.id,
            vector=vector,
            model=made_model,
            dims=made_dims,
        )
        embedded += 1

    known_chats = _pending(model, SOURCE_CHAT_MESSAGE)
    chat_query = session.query(ChatMessage).filter(ChatMessage.tenant_id == tenant_id)
    if known_chats:
        chat_query = chat_query.filter(~ChatMessage.id.in_(known_chats))
    for chat in chat_query.order_by(ChatMessage.id).limit(limit).all():
        try:
            vector, made_model, made_dims = _vector(chat.text or "")
        except Exception as exc:
            logger.warning("Embedding a chat message failed: %s", type(exc).__name__)
            skipped += 1
            continue
        service.store_source_embedding(
            tenant_id=tenant_id,
            source_type=SOURCE_CHAT_MESSAGE,
            source_id=chat.id,
            vector=vector,
            model=made_model,
            dims=made_dims,
        )
        embedded += 1

    return Embedded(embedded=embedded, skipped=skipped)


@celery_app.task(name="embed_missing_sources")
def embed_missing_sources(per_workspace_limit: int = 50) -> dict:
    """Embed what has no vector yet, workspace by workspace.

    Returns what it embedded and what it had to skip: a row that cannot be
    embedded is a thing somebody has to be able to see, not only a warning in
    a log nobody reads at 3am.
    """
    from sqlalchemy import distinct

    from app.models.activity import Activity

    session = worker_session()
    try:
        tenants = {row[0] for row in session.query(distinct(Activity.tenant_id)).all()}
        embedded = skipped = 0
        for tenant_id in tenants:
            result = embed_missing(session, tenant_id, limit=per_workspace_limit)
            embedded += result.embedded
            skipped += result.skipped
        return {"embedded": embedded, "skipped": skipped}
    finally:
        session.close()


@celery_app.task(name="poll_calendar_feeds")
def poll_calendar_feeds() -> int:
    """Every active feed, once. A failing feed is recorded, not raised."""
    session = worker_session()
    try:
        keys = (
            session.query(IngestKey)
            .filter(IngestKey.revoked_at.is_(None), IngestKey.feed_url.isnot(None))
            .all()
        )
        total = 0
        for key in keys:
            total += poll_one(session, key)
        return total
    finally:
        session.close()
