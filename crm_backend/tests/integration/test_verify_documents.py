# tests/integration/test_verify_documents.py
"""
The check that runs after a restore: a database row without its file is the
failure that looks fine until a customer opens a document.
"""
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND / "scripts"))

import verify_documents  # noqa: E402


def test_a_missing_document_is_reported(tmp_path, db_session, test_workspace):
    from app.services import file_store

    tenant, _roles = test_workspace
    stored = file_store.save(
        db_session,
        tenant.id,
        filename="missing.pdf",
        content=b"%PDF-1.4\n%%EOF\n",
        uploaded_by=None,
    )
    db_session.commit()

    root = Path(file_store.storage_root())
    # Only this file is asserted on: the test database carries rows other tests
    # inserted without bytes, and this check is expected to see those.
    good = [
        problem
        for problem in verify_documents.check(db_session, str(root))
        if stored.stored_name in problem
    ]
    assert good == [], good

    (root / stored.stored_name).unlink()

    problems = [
        problem
        for problem in verify_documents.check(db_session, str(root))
        if stored.stored_name in problem
    ]
    assert any("is missing" in problem for problem in problems), problems


def test_a_document_of_the_wrong_size_is_reported(tmp_path, db_session, test_workspace):
    from app.services import file_store

    tenant, _roles = test_workspace
    stored = file_store.save(
        db_session,
        tenant.id,
        filename="short.pdf",
        content=b"%PDF-1.4\n%%EOF\n",
        uploaded_by=None,
    )
    db_session.commit()

    root = Path(file_store.storage_root())
    (root / stored.stored_name).write_bytes(b"%PDF-1.4\n")

    problems = [
        problem
        for problem in verify_documents.check(db_session, str(root))
        if stored.stored_name in problem
    ]
    assert any("bytes on disk but the row says" in problem for problem in problems), problems
