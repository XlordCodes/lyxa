"""
The refusal that stops documents landing on the container's own disk.

A storage path on the image's filesystem works perfectly until the next deploy,
which throws the files away while the rows that point at them stay in the
database. Nothing about that is visible from the app, so it is refused at
startup, and these tests point the check at a real directory rather than
trusting the sentence.
"""
from pathlib import Path

import pytest

from app.core.config import settings
from app.services import file_store


def test_an_unmounted_path_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "FILE_STORAGE_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(settings, "FILE_STORAGE_ALLOW_UNMOUNTED", False)

    problem = file_store.storage_problem()

    assert problem is not None
    assert "Refusing to start" in problem
    # It has to name the path it found and what to do about it.
    assert str(tmp_path / "files") in problem
    assert "Mount a volume" in problem
    assert "FILE_STORAGE_ALLOW_UNMOUNTED" in problem


def test_the_default_path_is_the_one_that_bites(monkeypatch, tmp_path):
    """The shipped default is /tmp, which is never a mount, so it is refused."""
    monkeypatch.setattr(settings, "FILE_STORAGE_DIR", "/tmp/lyxa-files")
    monkeypatch.setattr(settings, "FILE_STORAGE_ALLOW_UNMOUNTED", False)
    assert file_store.storage_problem() is not None


def test_a_development_machine_may_opt_out(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "FILE_STORAGE_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(settings, "FILE_STORAGE_ALLOW_UNMOUNTED", True)
    # A development machine, which is the only place the flag is honoured.
    monkeypatch.setattr(file_store, "is_production", lambda: False)

    assert file_store.storage_problem() is None


def test_a_path_that_cannot_be_created_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "FILE_STORAGE_DIR", "/proc/definitely-not-writable/files")
    monkeypatch.setattr(settings, "FILE_STORAGE_ALLOW_UNMOUNTED", True)

    problem = file_store.storage_problem()
    assert problem is not None
    assert "cannot be created" in problem


def test_the_mounted_case_passes(monkeypatch):
    """
    A real mount point is accepted. /proc is a mount on every Linux host, which
    is what makes this test runnable without mounting anything.
    """
    monkeypatch.setattr(settings, "FILE_STORAGE_DIR", "/proc")
    monkeypatch.setattr(settings, "FILE_STORAGE_ALLOW_UNMOUNTED", False)

    problem = file_store.storage_problem()
    # /proc is a mount but not writable: the second half of the check, and the
    # one that catches a root-owned volume.
    assert problem is None or "not writable" in problem
