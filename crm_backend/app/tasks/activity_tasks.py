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
- A size cap and a timeout, so a slow or endless feed cannot hold the worker.

A failure is recorded on the key and the poll moves on. One broken feed must not
stop every other workspace's.
"""

import ipaddress
import logging
from dataclasses import dataclass
import socket
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

import requests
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


def _assert_public_url(url: str) -> str:
    """Refuse anything that is not a public http(s) endpoint, and return the host."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise FeedRefused("A feed URL must be http or https.")
    host = parsed.hostname
    if not host:
        raise FeedRefused("That feed URL has no host.")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except socket.gaierror as exc:
        raise FeedRefused("That feed host does not resolve.") from exc
    for address in addresses:
        if not _is_public(address):
            raise FeedRefused("That feed host is not a public address.")
    return host


def _connected_address(response) -> Optional[str]:
    """
    The address this response's socket actually connected to, or None.

    Read from the socket rather than from the URL, because the two can disagree:
    the guard above resolves the host once and the HTTP client resolves it again,
    and a host that answers the first lookup with a public address and the second
    with an internal one is the whole of a DNS-rebinding attack. Checking the
    socket is the only check that is about the connection that was made.
    """
    try:
        sock = response.raw._connection.sock
        if sock is None:
            sock = response.raw._fp.fp.raw._sock
        return sock.getpeername()[0]
    except Exception:  # noqa: BLE001 - no socket to read is not a refusal by itself
        return None


def _fetch(url: str) -> str:
    _assert_public_url(url)
    # Streamed, so the body is not read until the socket has been checked. A
    # rebinding host that got past the first lookup reaches an internal address,
    # but nothing it sends back is read or kept.
    response = requests.get(
        url,
        timeout=FEED_TIMEOUT_SECONDS,
        allow_redirects=False,
        headers={"Accept": "text/calendar"},
        stream=True,
    )
    try:
        peer = _connected_address(response)
        if peer is not None and not _is_public(peer):
            raise FeedRefused(
                "That feed host answered from a private address, so the feed was not read."
            )
        if response.status_code != 200:
            raise FeedRefused(f"The feed answered {response.status_code}.")
        content = response.content or b""
    finally:
        response.close()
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
    except requests.RequestException as exc:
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
