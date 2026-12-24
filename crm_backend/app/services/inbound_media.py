# app/services/inbound_media.py
"""
Module: Inbound Media
Context: A file a customer sent on WhatsApp

A customer sends a photo of a delivery, a voice note describing a problem, or a
purchase order as a PDF. The webhook used to log "handler not yet implemented"
and drop it, and the file was unrecoverable from that moment: Meta keeps the
media id for seven days and the download URL for five minutes, so a product that
does not fetch on arrival never has the file at all.

What this service does, and why in this order:

- **The row is written when the message is stored.** So the thread knows a file
  arrived even if the fetch never succeeds, and a redelivery of the same message
  finds the row instead of writing a second one.
- **The fetch happens in a worker, keyed on the message's wamid.** Not in the
  webhook: Meta retries a webhook it did not get a 200 for, and a slow download
  must not hold that request open. Not by queueing the URL: the URL is dead in
  five minutes, which is a queue's normal lifetime. The media id goes in the
  queue and the worker asks for a fresh URL.
- **The bytes go through the media store**, which is one interface with put and
  delete, so object storage can replace the volume without touching this file.
- **The row says which of four things is true**: pending, stored, too large, or
  failed - with a sentence for the last two that a person can act on.

The size cap is the document store's, because it is the same question: how large
a file will this product hold on a workspace's behalf. Anything past it is
recorded and not kept, and the thread says so rather than showing a message that
looks like it never had a file.
"""

import logging
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations.whatsapp_client import (
    MediaTooLarge,
    WhatsAppAPIError,
    whatsapp_client,
)
from app.models.chat import ChatMessage
from app.models.message_media import (
    STATE_FAILED,
    STATE_PENDING,
    STATE_STORED,
    STATE_TOO_LARGE,
    MessageMedia,
)
from app.services import file_store
from app.services.file_store import FileRefused
from app.services.channel_credentials import CredentialsNotConfigured, whatsapp_credentials
from app.services.media_store import MediaStoreError, media_store

logger = logging.getLogger(__name__)

#: What the thread says a file was when the customer wrote nothing with it. Only
#: used for the message's own text, never for the file.
LABELS = {
    "image": "Photo",
    "audio": "Voice note",
    "video": "Video",
    "document": "Document",
}

#: The types a browser may render in place. Everything else is served as a
#: download: an inline response of a type we did not expect is how a file a
#: stranger sent becomes a page in this app's own origin.
INLINE_TYPES = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/webp",
        "image/gif",
        "audio/ogg",
        "audio/mpeg",
        "audio/mp4",
        "audio/amr",
        "audio/wav",
    }
)


#: What the first bytes say a file is. Meta's claim is a claim: a file that says
#: image/png and is not a PNG renders as an empty frame in the thread, and the
#: workspace is left looking at a picture that will not open. The bytes decide,
#: and a file whose bytes are not a type we know is stored as opaque bytes.
SIGNATURES = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"RIFF", "audio/wav"),  # refined below: RIFF....WAVE
    (b"OggS", "audio/ogg"),
    (b"ID3", "audio/mpeg"),
    (b"fLaC", "audio/flac"),
    (b"%PDF-", "application/pdf"),
)

#: Types that need a second look past the first four bytes.
def sniff_media(content: bytes) -> Optional[str]:
    """
    The type these bytes are, or None when they are not one we recognise.

    Deliberately short: the point is to catch a file that is not what it claimed
    to be, not to be a complete type database. WEBP and MP4 both carry their type
    after a length or a box name, so they are matched on the bytes where it sits.
    """
    if not content:
        return None
    for signature, mime in SIGNATURES:
        if content.startswith(signature):
            if signature == b"RIFF":
                return "audio/wav" if content[8:12] == b"WAVE" else "video/webm" if content[8:12] == b"WEBM" else None
            return mime
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if len(content) > 12 and content[4:8] == b"ftyp":
        return "video/mp4"
    if content[4:8] == b"ftyp" and content[8:12] in (b"isom", b"mp41", b"mp42", b"avc1"):
        return "video/mp4"
    return None


def label_for(kind: str) -> str:
    """What a media kind is called on a screen, or "File" when it is not one we know."""
    return LABELS.get(kind, "File")


def record_arrival(
    db: Session,
    tenant_id: int,
    message: ChatMessage,
    *,
    kind: str,
    provider_media_id: Optional[str],
    mime_type: Optional[str] = None,
    filename: Optional[str] = None,
    byte_size: Optional[int] = None,
) -> MessageMedia:
    """
    Note that a file arrived with this message, before any bytes are fetched.

    Idempotent on the message's wamid: a Meta redelivery finds the row it wrote
    the first time. That is the same key the message itself is deduplicated on,
    so the two cannot disagree about whether this is a new message.
    """
    existing = (
        db.query(MessageMedia)
        .filter(MessageMedia.tenant_id == tenant_id, MessageMedia.wamid == message.message_id)
        .first()
    )
    if existing is not None:
        return existing

    row = MessageMedia(
        tenant_id=tenant_id,
        message_id=message.id,
        wamid=message.message_id,
        provider_media_id=provider_media_id,
        kind=kind,
        mime_type=mime_type,
        byte_size=byte_size,
        filename=file_store.safe_display_name(filename) if filename else None,
        state=STATE_PENDING,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _mark(row: MessageMedia, state: str, detail: Optional[str] = None, db: Optional[Session] = None) -> None:
    row.state = state
    row.detail = detail
    if db is not None:
        db.commit()


def fetch_and_store(db: Session, tenant_id: int, media_row_id: int) -> Optional[MessageMedia]:
    """
    Fetch one file from the provider and keep it, or say why it is not kept.

    Safe to call twice: a row already stored is left alone, so a redelivered
    webhook that queues the same file again cannot write a second copy.
    """
    row = (
        db.query(MessageMedia)
        .filter(MessageMedia.tenant_id == tenant_id, MessageMedia.id == media_row_id)
        .first()
    )
    if row is None:
        logger.warning("Inbound media %s is not in workspace %s; nothing to fetch.", media_row_id, tenant_id)
        return None

    if row.state == STATE_STORED:
        return row

    if not row.provider_media_id:
        _mark(
            row,
            STATE_FAILED,
            "WhatsApp did not send an id for the file, so it could not be fetched.",
            db,
        )
        return row

    try:
        phone_number_id, access_token = whatsapp_credentials(db, tenant_id)
    except CredentialsNotConfigured as exc:
        _mark(row, STATE_FAILED, "This workspace has no WhatsApp number configured, so the file could not be fetched.", db)
        logger.error("Inbound media %s: %s", row.id, exc)
        return row

    limit = file_store.max_bytes()

    try:
        details = whatsapp_client.get_media_metadata(access_token, row.provider_media_id)
    except WhatsAppAPIError as exc:
        logger.warning("Inbound media %s: WhatsApp refused the lookup: %s", row.id, exc)
        _mark(
            row,
            STATE_FAILED,
            "The file could not be retrieved from WhatsApp. A file is only fetchable for "
            "seven days after it is sent, so ask the customer to send it again.",
            db,
        )
        return row

    reported = details.get("file_size")
    try:
        reported = int(reported) if reported is not None else None
    except (TypeError, ValueError):
        reported = None

    if reported is not None and reported > limit:
        _mark(row, STATE_TOO_LARGE, _too_large_sentence(reported, limit), db)
        return row

    url = details.get("url")
    if not url:
        _mark(row, STATE_FAILED, "WhatsApp did not say where the file is, so it could not be fetched.", db)
        return row

    try:
        content, served_type = whatsapp_client.download_media(access_token, url, limit)
    except MediaTooLarge as exc:
        _mark(row, STATE_TOO_LARGE, _too_large_sentence(exc.size, limit), db)
        return row
    except WhatsAppAPIError as exc:
        logger.warning("Inbound media %s: the download failed: %s", row.id, exc)
        _mark(
            row,
            STATE_FAILED,
            "The file could not be retrieved from WhatsApp. A file is only fetchable for "
            "seven days after it is sent, so ask the customer to send it again.",
            db,
        )
        return row

    if not content:
        _mark(row, STATE_FAILED, "WhatsApp sent an empty file, so there is nothing to keep.", db)
        return row

    claimed = (row.mime_type or details.get("mime_type") or served_type or "").lower()
    actual = sniff_media(content)
    # What the file is, not what the provider said it was. A disagreement is kept
    # in the row's sentence so the thread can say why it is not showing a picture.
    mime_type = actual or "application/octet-stream"
    detail = None
    if actual is None:
        detail = (
            "This file is not a type this product can show, so it is kept as a download. "
            f"WhatsApp said it was {claimed or 'a file'}."
        )
    elif claimed and actual != claimed and not _compatible(actual, claimed):
        detail = (
            f"WhatsApp said this file was {claimed}, but its contents are {actual}. "
            "It is kept as what it actually is."
        )

    # Named for the row, not for this attempt: a worker killed between this write
    # and the commit below leaves one file, and the retry overwrites it rather
    # than leaving a second copy nobody's row points at.
    key = media_store.key_for(tenant_id, row.id, _extension_for(mime_type))
    try:
        media_store.put(key, content)
    except MediaStoreError as exc:
        logger.error("Inbound media %s: could not be written: %s", row.id, exc)
        _mark(row, STATE_FAILED, "The file could not be saved on this workspace's storage.", db)
        return row

    row.storage_key = key
    row.mime_type = mime_type
    row.byte_size = len(content)
    row.state = STATE_STORED
    row.detail = detail
    db.commit()
    db.refresh(row)
    logger.info("Inbound media %s stored: %s bytes of %s", row.id, row.byte_size, mime_type)
    return row


def _compatible(actual: str, claimed: str) -> bool:
    """
    Whether two names describe the same kind of file.

    A voice note comes as ``audio/ogg`` and the bytes are Ogg: the same thing.
    ``audio/ogg; codecs=opus`` and ``audio/ogg`` are the same thing. A claim of
    ``image/jpeg`` over PNG bytes is not.
    """
    return actual.split(";")[0].strip() == claimed.split(";")[0].strip()


def _too_large_sentence(size: int, limit: int) -> str:
    return (
        f"The customer sent a file of {size / (1024 * 1024):.1f} MB, which is larger than "
        f"the {limit // (1024 * 1024)} MB this workspace keeps. Ask them to send a smaller copy."
    )


def _extension_for(mime_type: Optional[str]) -> str:
    if not mime_type:
        return ""
    return {
        "image/jpeg": "jpg",
        "image/png": "png",
        "image/webp": "webp",
        "image/gif": "gif",
        "audio/ogg": "ogg",
        "audio/mpeg": "mp3",
        "audio/mp4": "m4a",
        "audio/amr": "amr",
        "audio/wav": "wav",
        "video/mp4": "mp4",
        "video/3gpp": "3gp",
        "application/pdf": "pdf",
    }.get(mime_type, "")


def stored_keys(db: Session, tenant_id: int, message_ids: Iterable[int]) -> list[str]:
    """Every file on the volume that belongs to these messages."""
    ids = list(message_ids)
    if not ids:
        return []
    rows = (
        db.query(MessageMedia.storage_key)
        .filter(
            MessageMedia.tenant_id == tenant_id,
            MessageMedia.message_id.in_(ids),
            MessageMedia.storage_key.isnot(None),
        )
        .all()
    )
    return [row[0] for row in rows]


def erase_for_messages(db: Session, tenant_id: int, message_ids: Iterable[int]) -> int:
    """
    Remove the files these messages carried, and answer with how many were
    actually on the volume.

    A file and a row are not the same count: a message can carry a row that says
    the file was too large to keep, or that it could not be fetched. Those rows
    are removed with the messages, but they were never files this workspace held,
    so counting them would put a number in front of a person that they cannot
    check against anything.

    Called inside the erasure's transaction, before it commits. The files go
    before the commit on purpose: if the commit fails, this workspace has lost a
    file it still has a row for - a row whose download answers "the file is no
    longer on disk" - which is recoverable by the customer sending it again. The
    other order leaves a customer's photo on the volume after the workspace has
    told them everything about them was erased, which is the failure that
    matters.
    """
    ids = list(message_ids)
    if not ids:
        return 0

    keys = stored_keys(db, tenant_id, ids)
    db.query(MessageMedia).filter(
        MessageMedia.tenant_id == tenant_id, MessageMedia.message_id.in_(ids)
    ).delete(synchronize_session=False)

    removed = 0
    for key in keys:
        # Asked before the delete, because delete() answers "it is gone" for a
        # file that was never there as well. The number in the answer is meant
        # to be one a person can check against the volume, so a key with no file
        # behind it is not counted - the row is still removed, it just never was
        # a file this workspace held.
        present = media_store.exists(key)
        media_store.delete(key)
        if present:
            removed += 1
    return removed


def retry_fetch(db: Session, tenant_id: int, media_id: int) -> MessageMedia:
    """
    Put a file that could not be fetched back in the queue.

    A fetch that failed on a bad minute is not a file that is gone: the provider
    keeps a media id fetchable for seven days, so the sentence in the thread said
    more than the product knew. This is the way back from it - the row goes to
    pending and the same worker that would have fetched it on arrival is asked
    again.

    Refuses when there is nothing to retry, and says what the row is instead, so
    the answer is not a 404 that reads as "your file does not exist".
    """
    row = (
        db.query(MessageMedia)
        .filter(MessageMedia.tenant_id == tenant_id, MessageMedia.id == media_id)
        .first()
    )
    if row is None:
        raise LookupError("no file with that id in this workspace")

    if row.state == STATE_STORED:
        raise FileRefused("That file is already here, so there is nothing to fetch.")
    if row.state == STATE_TOO_LARGE:
        raise FileRefused(
            "That file was too large to keep. Fetching it again would fetch the same "
            "size: ask the customer for a smaller copy."
        )
    if not row.provider_media_id:
        raise FileRefused(
            "WhatsApp never sent an id for that file, so there is nothing to ask it for."
        )

    row.state = STATE_PENDING
    row.detail = None
    db.commit()
    db.refresh(row)
    return row


#: What the thread says when the queue itself is the thing that failed. The row
#: goes back to failed rather than staying pending: a pending row nothing will
#: ever pick up is worse than a failed one, because it looks like progress.
#:
#: Two sentences, because they are two different situations and one of them is
#: not going to fix itself. "Try again in a moment" is true of a queue that is
#: briefly busy and false of a queue that is not running at all - on the machine
#: this was found on, there was no Redis, so the old sentence invited a retry
#: that could never work.
QUEUE_NOT_CONFIGURED = (
    "This workspace has no queue set up, so files cannot be fetched. Ask whoever "
    "runs this workspace to set one up - trying again will not help."
)
QUEUE_NOT_RUNNING = (
    "The queue that fetches files is not running, so nothing is being fetched. "
    "Trying again will work once it is back - ask whoever runs this workspace if "
    "it stays down."
)
#: Kept for the callers that only want "the queue refused this".
QUEUE_UNAVAILABLE = QUEUE_NOT_RUNNING


def queue_unavailable_sentence() -> str:
    """
    Which of the two it is: no queue configured, or a queue that is not answering.

    The broker URL is built from the settings, so "not configured" means there is
    no host to reach at all. Everything else is a queue that exists and is down,
    which is a different sentence and a different next step.
    """
    from app.core.config import settings

    if not (settings.REDIS_HOST or "").strip():
        return QUEUE_NOT_CONFIGURED
    return QUEUE_NOT_RUNNING


def mark_queue_unavailable(db: Session, tenant_id: int, media_id: int) -> MessageMedia:
    """
    Put a row the queue refused back to failed, with the reason on it.

    Only for the case where the fetch was never handed to a worker. The row had
    already been set to pending by retry_fetch, and leaving it there would tell
    the thread a fetch is in flight when nothing is holding it.
    """
    row = (
        db.query(MessageMedia)
        .filter(MessageMedia.tenant_id == tenant_id, MessageMedia.id == media_id)
        .first()
    )
    if row is None:
        raise LookupError("no file with that id in this workspace")
    _mark(row, STATE_FAILED, queue_unavailable_sentence(), db)
    db.refresh(row)
    return row


def find(db: Session, tenant_id: int, media_id: int) -> Optional[MessageMedia]:
    """
    One row, in this workspace or not at all.

    The tenant filter is the whole point: a media id from another workspace must
    answer exactly what an id that never existed answers.
    """
    return (
        db.query(MessageMedia)
        .filter(MessageMedia.tenant_id == tenant_id, MessageMedia.id == media_id)
        .first()
    )


def open_for_read(db: Session, tenant_id: int, media_id: int) -> tuple[MessageMedia, bytes]:
    """
    The row and its bytes, for the download route.

    Raises LookupError when the file is not this workspace's or was never
    stored, so a caller cannot tell "another workspace's file" from "no such
    file".
    """
    row = (
        db.query(MessageMedia)
        .filter(MessageMedia.tenant_id == tenant_id, MessageMedia.id == media_id)
        .first()
    )
    if row is None or row.state != STATE_STORED or not row.storage_key:
        raise LookupError("no stored file with that id in this workspace")
    try:
        return row, media_store.read(row.storage_key)
    except MediaStoreError as exc:
        raise LookupError("the file is no longer on this workspace's storage") from exc
