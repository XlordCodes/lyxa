# crm_backend/ops/move_storage_root.py
"""
Move the files the product already wrote to the directory it now writes to.

``FILE_STORAGE_DIR`` used to default to ``/tmp/northstar-files`` and now defaults
to ``/tmp/lyxa-files``. The keys in the database are relative to that root -
``<workspace>/<name>`` - so nothing in the data changes; the bytes have to move.

Run once, before the new code serves a request:

    python -m ops.move_storage_root

It refuses rather than guessing when both directories exist, because the only
two outcomes that matter are "the files moved" and "somebody must look". Leaving
the old directory behind as a fallback is the thing this exists to prevent: two
roots is a store where half the files are invisible depending on which line of
code looks for them.
"""

import shutil
import sys
from pathlib import Path

from app.core.config import settings

OLD = Path("/tmp/northstar-files")


def main() -> int:
    new = Path(settings.FILE_STORAGE_DIR or "/tmp/lyxa-files")
    if not OLD.exists():
        print(f"nothing to move: {OLD} does not exist")
        return 0
    if new.exists() and any(new.iterdir()):
        print(
            f"refusing: both {OLD} and {new} exist and {new} is not empty. "
            "Move the files by hand and say which one is the store.",
            file=sys.stderr,
        )
        return 2
    new.parent.mkdir(parents=True, exist_ok=True)
    if new.exists():
        new.rmdir()
    shutil.move(str(OLD), str(new))
    count = sum(1 for path in new.rglob("*") if path.is_file())
    print(f"moved {count} files from {OLD} to {new}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
