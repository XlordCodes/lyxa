# tests/integration/test_a_failed_upload_leaves_no_file.py
"""
The class this covers: **bytes on the volume that no row names.**

The download route finds a file through its row. Retention and erasure delete
what rows point at. A file with no row is therefore invisible to every one of
them - and to erasure most of all, which is the one that promises a customer
their document is gone.

`file_store.save` wrote the bytes first and committed the row second. A commit
that failed - a database that went away, a request cancelled, a process killed -
left the document on the volume with nothing naming it, and asking to be erased
did not remove it.

The fix is the order: the bytes go down beside the name they will have, the row
is committed, and only then are the bytes moved into place. A failure at the
commit takes the bytes away with it. The one state the reverse order leaves - a
row whose file is not there - is a state the product already reports, and it is
recoverable; a file nobody can account for is not.
"""

import os
import time

import pytest
from sqlalchemy import text

from app.models.stored_file import StoredFile
from app.services import file_store

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<<>>\n%%EOF\n"


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A store of this test's own, so what is on the volume can be counted."""
    root = tmp_path / "files"
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(file_store, "storage_root", lambda: root)
    return root


def _everything_on_the_volume(root):
    return sorted(p.name for p in root.rglob("*") if p.is_file())


def test_a_commit_that_fails_leaves_nothing_on_the_volume(db_session, store, monkeypatch):
    """
    The write landed, the commit did not. Nothing should be left behind, because
    nothing can name what is left.
    """
    tenant_id = db_session.execute(
        text(
            "INSERT INTO tenants (name) VALUES ('Upload Failure') RETURNING id"
        )
    ).scalar_one()
    db_session.commit()

    def refuse():
        raise RuntimeError("the database went away between the write and the commit")

    monkeypatch.setattr(db_session, "commit", refuse)

    with pytest.raises(RuntimeError):
        file_store.save(db_session, tenant_id, filename="invoice.pdf", content=PDF)

    assert _everything_on_the_volume(store) == [], "no bytes, and no .part file either"

    # What a failed commit leaves in the session is not a row in the table; ask
    # the table, after the rollback a failed commit is followed by.
    db_session.rollback()
    rows = db_session.query(StoredFile).filter(StoredFile.tenant_id == tenant_id).all()
    assert rows == [], "and no row claiming a file that is not there"


def test_a_successful_upload_leaves_exactly_one_file_and_a_row_that_names_it(
    db_session, store
):
    tenant_id = db_session.execute(
        text(
            "INSERT INTO tenants (name) VALUES ('Upload Success') RETURNING id"
        )
    ).scalar_one()
    db_session.commit()

    row = file_store.save(db_session, tenant_id, filename="invoice.pdf", content=PDF)

    assert row.stored_name
    assert _everything_on_the_volume(store) == [row.stored_name], "one file, named by its row"
    assert (store / row.stored_name).read_bytes() == PDF


def test_the_sweeper_removes_half_written_files_and_leaves_fresh_ones(store):
    """
    A kill during the write itself leaves a .part file that no row names. Only
    time can reach it, so the retention task runs this.
    """
    old = store / "abandoned.part"
    old.write_bytes(b"half a document")
    stale = time.time() - 48 * 3600
    os.utime(old, (stale, stale))

    fresh = store / "still-being-written.part"
    fresh.write_bytes(b"in progress")

    removed = file_store.sweep_partials(older_than_seconds=24 * 3600)

    assert removed == 1
    assert not old.exists(), "the abandoned one is gone"
    assert fresh.exists(), "the one being written right now is left alone"
