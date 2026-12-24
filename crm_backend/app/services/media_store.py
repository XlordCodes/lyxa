# app/services/media_store.py
"""
Module: Media Store
Context: Where the files a customer sent actually live

The bytes of an inbound file go somewhere, and the row that describes the file
records a key rather than a path. This module is the only thing that knows where
that key points.

Two methods, because that is the whole of what the product does with a file it
received: put it, and delete it when the customer asks for their data to be
erased. A read method comes with them so the download route has one way to ask
for bytes, but the point of the interface is the first two - object storage can
replace the volume underneath without a caller noticing, and the erasure path
keeps working when it does.

Why not ``file_store``: that store re-encodes images to strip metadata, and it
accepts three document types. Both are right for a document a workspace attaches
to a record, and both are wrong here. A voice note is not an image and cannot be
re-encoded by a decoder that draws pictures, and a customer's photo is the
customer's file - the workspace is being shown what they sent, not issued a copy
with the metadata removed.

What is kept from that store: the key is ours (a uuid), never the name the
customer's file had, so no name a stranger chose ever touches the filesystem; and
every path is resolved and checked to be inside the root before anything is read
or written.
"""

import logging
import os
import uuid
from pathlib import Path
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

#: Under the same mounted volume the document store uses, in its own directory:
#: one volume to mount, two stores with different rules in it.
SUBDIRECTORY = "inbound-media"


class MediaStoreError(Exception):
    """The bytes could not be put, read or removed."""


class VolumeMediaStore:
    """Files on the mounted volume, named by a key this product generated."""

    def __init__(self, root: Optional[Path] = None):
        self._root = root

    @property
    def root(self) -> Path:
        """The directory media is written under, created if it is not there yet."""
        root = self._root or (Path(settings.FILE_STORAGE_DIR or "/tmp/lyxa-files") / SUBDIRECTORY)
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _path_for(self, key: str) -> Path:
        """
        The file a key names, refusing anything that would leave the root.

        The key is generated here, so this cannot fail for a key this product
        wrote. It is checked anyway because the key is a database column: a row
        edited by hand, or a future caller that builds a key from something a
        customer supplied, must not be able to name a file outside the store.
        """
        root = self.root.resolve()
        candidate = (root / key).resolve()
        if candidate != root and root not in candidate.parents:
            raise MediaStoreError(f"refusing a key outside the media store: {key!r}")
        return candidate

    def new_key(self, tenant_id: int, extension: str = "") -> str:
        """A name for a file that says which workspace it belongs to and nothing else."""
        suffix = f".{extension.lstrip('.')}" if extension else ""
        return f"{int(tenant_id)}/{uuid.uuid4().hex}{suffix}"

    def key_for(self, tenant_id: int, row_id: int, extension: str = "") -> str:
        """The key one row's bytes live at, the same key every time it is asked for.

        A fresh uuid per attempt is a second copy of the same file when the
        first attempt died between writing the bytes and recording the key: the
        worker is killed, the message goes back on the queue, and the retry
        cannot know which name the dead process chose. Naming the file after the
        row makes the retry write over its own bytes instead of beside them, and
        a half-finished attempt leaves one file, not two.

        The name is not a secret and does not need to be: reading goes through
        the row, which is looked up under the workspace that owns it.
        """
        suffix = f".{extension.lstrip('.')}" if extension else ""
        return f"{int(tenant_id)}/row-{int(row_id)}{suffix}"

    def put(self, key: str, content: bytes) -> str:
        """
        Write the bytes and answer with the key.

        Written beside the target and renamed into place, so a reader never sees
        half a file: the row says ``stored`` only after this returns.
        """
        path = self._path_for(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".part")
        try:
            temporary.write_bytes(content)
            os.replace(temporary, path)
        except OSError as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise MediaStoreError(f"could not write the file: {exc}") from exc
        return key

    def read(self, key: str) -> bytes:
        """The bytes for a key, or a MediaStoreError saying the file is not on the volume."""
        path = self._path_for(key)
        try:
            return path.read_bytes()
        except OSError as exc:
            raise MediaStoreError(f"the file is not on the volume: {exc}") from exc

    def exists(self, key: str) -> bool:
        """Whether the file is on the volume right now."""
        return self._path_for(key).is_file()

    def delete(self, key: str) -> bool:
        """
        Remove the file. True when it is gone, including when it was already.

        A missing file is not a failure for a delete: the caller's intent is that
        nothing remains, and it does not.
        """
        try:
            self._path_for(key).unlink(missing_ok=True)
        except OSError as exc:
            logger.error("Could not delete inbound media %s: %s", key, exc)
            return False
        return True


#: The store this product uses. One instance, so a test can point it elsewhere
#: with a temporary root and every caller follows.
media_store = VolumeMediaStore()
