#!/usr/bin/env python3
"""
Every document the database points at must exist on disk.

A restored database that points at files which are not there is worse than a
failed restore: it looks fine until a customer opens a document. This walks the
stored file rows and checks the bytes, and it is meant to run after a restore and
on a schedule.

    DATABASE_URL=postgresql://... FILE_STORAGE_DIR=/data python scripts/verify_documents.py

Exits non-zero and lists what is missing. A size mismatch is also a failure: the
file that is there is not the file the row recorded.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, text  # noqa: E402


def check(database, storage_dir: str) -> list[str]:
    """
    The documents that do not match their row.

    ``database`` is a connection string for the command line, or a session when a
    test needs to see rows inside its own transaction.
    """
    root = Path(storage_dir)
    if hasattr(database, "execute"):
        rows = database.execute(
            text("select id, stored_name, filename, byte_size from stored_files order by id")
        ).all()
    else:
        engine = create_engine(str(database))
        try:
            with engine.connect() as connection:
                rows = connection.execute(
                    text("select id, stored_name, filename, byte_size from stored_files order by id")
                ).all()
        finally:
            engine.dispose()

    problems: list[str] = []
    if not root.is_dir():
        return [f"FILE_STORAGE_DIR {str(root)!r} is not a directory, so no document was checked"]

    for file_id, stored_name, filename, byte_size in rows:
        path = root / stored_name
        if not path.is_file():
            problems.append(f"file {file_id} ({filename}) is missing: {path}")
            continue
        actual = path.stat().st_size
        if byte_size is not None and actual != byte_size:
            problems.append(
                f"file {file_id} ({filename}) is {actual} bytes on disk but the row says "
                f"{byte_size}: {path}"
            )
    return problems


def main() -> int:
    database_url = os.environ.get("DATABASE_URL")
    storage_dir = os.environ.get("FILE_STORAGE_DIR")
    if not database_url or not storage_dir:
        print(
            "DATABASE_URL and FILE_STORAGE_DIR must both be set: without them nothing can be checked.",
            file=sys.stderr,
        )
        return 2

    problems = check(database_url, storage_dir)
    if problems:
        print(f"{len(problems)} document(s) do not match the database:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("Every document the database points at is on disk with the recorded size.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
