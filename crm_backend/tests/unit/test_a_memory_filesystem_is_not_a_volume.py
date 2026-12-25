# A memory filesystem is not a volume
#
# The class: a check that passes something wearing the shape of the thing it was
# meant to catch. The startup check refused a storage path that was not a mount,
# because files on the container's own disk are lost on the next deploy. A tmpfs
# mounted at that path *is* a mount, so the check passed it - and everything
# written there is lost on the next restart just the same, while the database
# rows that point at the files stay. The path looks more like a volume than the
# failure it is.
#
# So the filesystem type is read as well, from the kernel's own mount table, and
# an in-memory filesystem is refused with the same escape hatch as the other
# case. These tests are the rule, and the first two were green before the fix
# when they should have been red.

from pathlib import Path

import pytest

from app.core.config import settings
from app.services import file_store


@pytest.fixture
def looks_mounted(monkeypatch):
    """A path that passes every check the old code had: a mount, and writable."""
    monkeypatch.setattr(file_store.os.path, "ismount", lambda path: True)
    monkeypatch.setattr(file_store.os, "access", lambda path, mode: True)
    monkeypatch.setattr(settings, "FILE_STORAGE_ALLOW_UNMOUNTED", False)
    monkeypatch.setattr(file_store, "is_production", lambda: False)


def test_a_tmpfs_path_is_refused(monkeypatch, tmp_path, looks_mounted):
    monkeypatch.setattr(settings, "FILE_STORAGE_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(file_store, "filesystem_at", lambda path, mounts=None: "tmpfs")

    problem = file_store.storage_problem()

    assert problem is not None
    assert "tmpfs" in problem
    assert "lost on restart" in problem
    assert "FILE_STORAGE_ALLOW_UNMOUNTED" in problem


def test_a_ramfs_path_is_refused(monkeypatch, tmp_path, looks_mounted):
    monkeypatch.setattr(settings, "FILE_STORAGE_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(file_store, "filesystem_at", lambda path, mounts=None: "ramfs")

    assert file_store.storage_problem() is not None


def test_the_development_opt_out_covers_it(monkeypatch, tmp_path, looks_mounted):
    """The one way to run on storage that is meant to be disposable."""
    monkeypatch.setattr(settings, "FILE_STORAGE_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(settings, "FILE_STORAGE_ALLOW_UNMOUNTED", True)
    monkeypatch.setattr(file_store, "filesystem_at", lambda path, mounts=None: "tmpfs")

    assert file_store.storage_problem() is None


def test_an_unknown_filesystem_falls_through_to_the_mount_check(monkeypatch, tmp_path):
    """
    A kernel with no /proc is no evidence, not a pass: the old refusal still runs.

    Guessing here would be worse than not knowing, because the answer is a
    startup that either loses files or refuses a perfectly good volume.
    """
    monkeypatch.setattr(settings, "FILE_STORAGE_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(settings, "FILE_STORAGE_ALLOW_UNMOUNTED", False)
    monkeypatch.setattr(file_store, "filesystem_at", lambda path, mounts=None: None)
    monkeypatch.setattr(file_store.os.path, "ismount", lambda path: False)

    problem = file_store.storage_problem()

    assert problem is not None
    assert "not a mounted volume" in problem


def test_the_longest_mount_point_is_the_one_that_counts(tmp_path):
    """A volume with a tmpfs inside it: the file belongs to the tmpfs."""
    mounts = tmp_path / "mounts"
    mounts.write_text(
        "/dev/sda1 / ext4 rw 0 0\n"
        "/dev/sdb1 /data ext4 rw 0 0\n"
        "tmpfs /data/cache tmpfs rw 0 0\n"
    )

    assert file_store.filesystem_at(Path("/data/cache/thumbs/a.jpg"), str(mounts)) == "tmpfs"
    assert file_store.filesystem_at(Path("/data/documents/a.pdf"), str(mounts)) == "ext4"
    assert file_store.filesystem_at(Path("/etc/hosts"), str(mounts)) == "ext4"


def test_a_mount_point_with_a_space_in_it_still_matches(tmp_path):
    """The kernel writes a space as \\040, so a path with one would never match."""
    mounts = tmp_path / "mounts"
    mounts.write_text("/dev/sdc1 /mnt/my\\040volume ext4 rw 0 0\n")

    assert file_store.filesystem_at(Path("/mnt/my volume/files/a.pdf"), str(mounts)) == "ext4"


def test_a_mount_table_that_cannot_be_read_is_no_evidence(tmp_path):
    assert file_store.filesystem_at(Path("/data/x"), str(tmp_path / "missing")) is None


def test_the_disposable_storage_flag_is_refused_in_production(monkeypatch, tmp_path):
    """
    The flag may soften the check on a laptop and never on a deployment.

    A setting carried across from a development machine to a deploy is the way
    this goes wrong, and a flag that only warns would let it through silently -
    so startup stops and says which flag and why.
    """
    monkeypatch.setattr(settings, "FILE_STORAGE_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(settings, "FILE_STORAGE_ALLOW_UNMOUNTED", True)
    monkeypatch.setattr(file_store, "is_production", lambda: True)

    problem = file_store.storage_problem()

    assert problem is not None
    assert "FILE_STORAGE_ALLOW_UNMOUNTED" in problem
    assert "production" in problem
    assert "Refusing to start" in problem


def test_the_flag_still_softens_the_check_on_a_development_machine(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "FILE_STORAGE_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(settings, "FILE_STORAGE_ALLOW_UNMOUNTED", True)
    monkeypatch.setattr(file_store, "is_production", lambda: False)

    assert file_store.storage_problem() is None
