# app/services/file_store.py
"""
Module: File Store
Context: Documents a workspace attaches to a record

A small store for the files a CRM carries: a GST invoice the accountant issued
somewhere else, a purchase order, a signed delivery note. It exists because the
product is not the accounting system - it carries the document, it does not
issue it.

Three rules, all of them because a file is the one input a customer supplies
that later gets served back to a person:

- **The type comes from the bytes, not the name.** A file called ``.pdf`` that
  starts with ``<html>`` is not a PDF, and serving it as one is how a stored file
  becomes a stored XSS.
- **The size is capped before the bytes are kept.**
- **The name on disk is ours.** The original name is stored as data and used only
  in the download's Content-Disposition, so a name like ``../../etc/passwd``
  never touches the filesystem.
- **The extension has to agree with the bytes.** A name that claims a type the
  bytes are not is refused, and so is a name from the list of things a browser
  would run.

Files live outside the web root and are only ever served through a route that
checks the workspace first.
"""

import hashlib
import logging
import os
import uuid
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image, UnidentifiedImageError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.stored_file import StoredFile

logger = logging.getLogger(__name__)

#: The types this store accepts, and how each one is recognised from its bytes.
#: Anything not here is refused rather than guessed at.
SIGNATURES: Tuple[Tuple[str, bytes], ...] = (
    ("application/pdf", b"%PDF-"),
    ("image/png", b"\x89PNG\r\n\x1a\n"),
    ("image/jpeg", b"\xff\xd8\xff"),
)

#: The extensions that go with those types. A name whose extension is not here,
#: or is here with a different type than the bytes, is refused: a document whose
#: name says one thing and whose contents are another is how a stored file gets
#: opened as something other than a document.
ALLOWED_EXTENSIONS = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}

#: Refused by name, with a message that says why rather than "not supported".
#: The byte check already rejects these - none of them starts with a PDF, PNG or
#: JPEG signature - so this exists to refuse them clearly and to refuse them even
#: if a later signature is ever added.
REFUSED_EXTENSIONS = frozenset(
    {".html", ".htm", ".xhtml", ".svg", ".svgz", ".js", ".mjs", ".xml", ".exe", ".scr",
     ".bat", ".cmd", ".com", ".jar", ".msi", ".lnk", ".vbs", ".ps1", ".hta"}
)

#: 10 MB. A GST invoice is a page or two; anything larger is a mistake or an
#: attempt to fill the disk.
DEFAULT_MAX_BYTES = 10 * 1024 * 1024

#: An image is decoded to be re-encoded, and a small file can decode to a very
#: large picture: 40 million pixels is a 40 MB bitmap in memory, which is the
#: most this store will spend on one upload. A file above it is refused rather
#: than decoded.
MAX_IMAGE_PIXELS = 40_000_000


class FileRefused(ValueError):
    """The file cannot be stored, with a reason a person can act on."""

    status_code = 400


def sniff(content: bytes) -> Optional[str]:
    """The type these bytes actually are, or None when it is not one we keep."""
    for mime, signature in SIGNATURES:
        if content.startswith(signature):
            return mime
    return None


def reencode_image(content: bytes, mime: str) -> bytes:
    """
    The same picture, drawn again from its pixels.

    An image is not just its pixels: the file around them can carry EXIF, colour
    profiles, comments, XMP and trailing bytes, and anything in there is served
    back to whoever opens the document later. Re-encoding throws all of it away,
    because the only thing kept is what was decoded - so a payload hidden in a
    metadata field or appended after the image data does not survive the upload.
    The picture itself is unchanged to the eye; the file is not the file the
    customer sent.
    """
    fmt = "PNG" if mime == "image/png" else "JPEG"
    signature = b"\x89PNG\r\n\x1a\n" if fmt == "PNG" else b"\xff\xd8\xff"
    try:
        with Image.open(BytesIO(content)) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise FileRefused(
                    "That image is larger than this store decodes. Attach a smaller copy."
                )
            image.load()
            if fmt == "JPEG":
                if image.mode not in ("RGB", "L"):
                    image = image.convert("RGB")
            elif image.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                image = image.convert("RGBA")
            out = BytesIO()
            # No exif, icc_profile, comment or pnginfo argument is passed, so
            # Pillow writes the pixels and nothing else.
            image.save(out, format=fmt, optimize=True)
    except FileRefused:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise FileRefused(
            "That file starts like an image but could not be read as one, so it was "
            "refused rather than stored and served back."
        ) from exc

    reencoded = out.getvalue()
    if not reencoded.startswith(signature):
        raise FileRefused("That image could not be re-encoded, so it was not stored.")
    return reencoded


def storage_root() -> Path:
    """The directory files are written under, created if it is not there yet."""
    root = Path(settings.FILE_STORAGE_DIR or "/tmp/lyxa-files")
    root.mkdir(parents=True, exist_ok=True)
    return root


def storage_problem() -> Optional[str]:
    """
    What is wrong with where documents are being written, or None when it is safe.

    Called at startup. A storage path on the container's own filesystem is the
    failure this exists to prevent: it works perfectly until the next deploy,
    which throws the files away while the database rows that point at them stay.
    Nothing about that is visible from the app, so it has to be refused before it
    serves a single upload.
    """
    root = Path(settings.FILE_STORAGE_DIR or "/tmp/lyxa-files")
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return (
            f"FILE_STORAGE_DIR is {str(root)!r} and cannot be created ({exc}). Point it at "
            f"the mounted volume the deployment keeps documents on."
        )

    if settings.FILE_STORAGE_ALLOW_UNMOUNTED:
        return None

    if not os.path.ismount(root):
        return (
            f"Refusing to start: FILE_STORAGE_DIR is {str(root)!r}, which is not a mounted "
            f"volume. Documents written there live on the container's own disk and are lost "
            f"on the next deploy, while the rows that point at them stay in the database. "
            f"Mount a volume at that path and set FILE_STORAGE_DIR to it, or set "
            f"FILE_STORAGE_ALLOW_UNMOUNTED=true on a development machine."
        )

    if not os.access(root, os.W_OK):
        return (
            f"Refusing to start: FILE_STORAGE_DIR is {str(root)!r} and is not writable by the "
            f"user this process runs as (uid {os.getuid()}). A mounted volume arrives owned by "
            f"root; the entrypoint takes ownership of it and drops to appuser, which needs the "
            f"container to start as root (RAILWAY_RUN_UID=0)."
        )

    return None


def max_bytes() -> int:
    """The largest file the store will keep, read per call so a deployment can change it."""
    return int(settings.FILE_MAX_BYTES or DEFAULT_MAX_BYTES)


def safe_display_name(name: str) -> str:
    """The name to show, stripped of any path a client tried to include."""
    base = os.path.basename(name or "").strip()
    cleaned = "".join(ch for ch in base if ch.isprintable() and ch not in '\\/:*?"<>|')
    return cleaned[:200] or "document"


def content_disposition(name: str) -> str:
    """
    An attachment header that survives a name outside ASCII.

    The plain ``filename`` is a fallback for old clients and is reduced to ASCII;
    ``filename*`` carries the real name percent-encoded, which is what a browser
    uses. Without the second form an invoice named in Devanagari arrives as a row
    of question marks.
    """
    from urllib.parse import quote

    clean = safe_display_name(name)
    fallback = clean.encode("ascii", "replace").decode("ascii").replace("?", "_")
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(clean, safe='')}"


@dataclass
class Stored:
    row: StoredFile
    path: Path


def save(
    db: Session,
    tenant_id: int,
    *,
    filename: str,
    content: bytes,
    uploaded_by: Optional[int] = None,
) -> StoredFile:
    """
    Keep a file and return its row.

    The bytes are checked before anything is written: empty and oversized files
    are refused, the type comes from the bytes rather than the name, and the name
    on disk is one this module made up. The original name is stored as data.
    """
    if not content:
        raise FileRefused("The file is empty.")
    if len(content) > max_bytes():
        raise FileRefused(
            f"That file is larger than {max_bytes() // (1024 * 1024)} MB. "
            "Attach a smaller copy."
        )

    mime = sniff(content)
    if mime is None:
        raise FileRefused(
            "That file is not a PDF, PNG or JPEG. The store keeps those three "
            "because they cannot run code when they are opened."
        )

    extension = Path(filename or "").suffix.lower()
    if extension in REFUSED_EXTENSIONS:
        raise FileRefused(
            f"A {extension} file is not kept here. That kind of file is opened as a "
            "program rather than a document, so it is refused whatever it contains."
        )
    if extension and extension not in ALLOWED_EXTENSIONS:
        raise FileRefused(
            f"Only PDF, PNG and JPEG documents are kept, and this one is named {extension}. "
            "Rename it to the type it actually is, or attach a PDF."
        )
    if extension and ALLOWED_EXTENSIONS[extension] != mime:
        raise FileRefused(
            f"The name says {extension} but the bytes are {mime}. A document has to be "
            "what its name says it is, so this one was refused rather than relabelled."
        )

    if mime in ("image/png", "image/jpeg"):
        content = reencode_image(content, mime)
        if len(content) > max_bytes():
            raise FileRefused(
                f"That image is larger than {max_bytes() // (1024 * 1024)} MB once decoded. "
                "Attach a smaller copy."
            )

    digest = hashlib.sha256(content).hexdigest()
    stored_name = f"{uuid.uuid4().hex}"
    path = storage_root() / stored_name

    # The bytes go down beside the name they will have, and are moved into place
    # only after the row that points at them is committed.
    #
    # The order matters for erasure. Written first and committed second, a failed
    # commit - a database that went away, a request cancelled, a process killed -
    # left the file on the volume with no row naming it. Nothing could find it:
    # not the download route, not retention, and not the erasure path, which
    # deletes what rows point at. A customer who asked to be erased kept their
    # document. The reverse order can leave a row whose file is not there, and
    # that is a state the product already reports ("That file is no longer
    # stored here") instead of a file nobody can account for.
    #
    # A kill during the write itself leaves a ``.part`` file, which no row names
    # either, so ``sweep_partials`` ages those out.
    temporary = path.with_name(path.name + ".part")
    temporary.write_bytes(content)
    row = StoredFile(
        tenant_id=tenant_id,
        filename=safe_display_name(filename),
        stored_name=stored_name,
        mime_type=mime,
        byte_size=len(content),
        sha256=digest,
        uploaded_by=uploaded_by,
    )
    try:
        db.add(row)
        db.commit()
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    os.replace(temporary, path)
    db.refresh(row)
    return row


def path_for(row: StoredFile) -> Path:
    """Where this row's bytes live: the stored name under the storage root."""
    return storage_root() / row.stored_name


def read(db: Session, tenant_id: int, file_id: int) -> Tuple[StoredFile, bytes]:
    """
    The row and its bytes, for a file in this workspace.

    Another workspace's id and a row whose bytes have gone are both refused with
    a sentence rather than a bare 404, because the two need different answers.
    """
    row = (
        db.query(StoredFile)
        .filter(StoredFile.id == file_id, StoredFile.tenant_id == tenant_id)
        .first()
    )
    if row is None:
        raise FileRefused("That file is not in this workspace.")
    path = path_for(row)
    if not path.exists():
        raise FileRefused("That file is no longer stored here.")
    return row, path.read_bytes()


def sweep_partials(older_than_seconds: int = 24 * 3600) -> int:
    """
    Remove half-written files a killed upload left behind.

    A ``.part`` file is written before its row is committed, so a process that
    dies mid-write leaves bytes nothing points at. No row names them, which
    means erasure cannot find them either; the only thing that can is time. This
    is called from the retention task, which already runs on a schedule.
    """
    import time

    cutoff = time.time() - older_than_seconds
    removed = 0
    for path in storage_root().glob("*.part"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except FileNotFoundError:
            continue
    return removed
