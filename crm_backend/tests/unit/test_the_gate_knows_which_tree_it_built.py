# The gate knows which tree it built
#
# The class: a check that measures what happened rather than what is true. The
# gate ran pytest over the working tree and reported the verdict against the sha
# in HEAD, so a run with uncommitted edits said "green <sha>" about a tree nobody
# could check out - and a broken import went through a green gate because the
# file pytest would have failed on was never the file that ran.
#
# So the gate asks what tree it is looking at before it measures anything, and
# refuses to report about one that is not the commit. The harness records the
# same hash, so two greens can be compared instead of assumed equal.
#
# These tests exercise the library the two scripts share, and run the gate
# itself against a dirty tree - which it must refuse before it touches Postgres.

import subprocess
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
LIB = BACKEND / "ops" / "gate_lib.sh"


def _run(script: str, cwd: Path) -> str:
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "a.txt").write_text("one\n")
    _git(tmp_path, "add", "a.txt")
    _git(tmp_path, "commit", "-q", "-m", "one")
    return tmp_path


def test_a_committed_tree_is_clean(repo: Path):
    out = _run(f'source "{LIB}"; tree_state "{repo}"', repo)
    kind, tree = out.split()
    assert kind == "clean"
    assert len(tree) == 64


def test_an_uncommitted_edit_makes_it_dirty_and_changes_the_hash(repo: Path):
    before = _run(f'source "{LIB}"; tree_state "{repo}"', repo).split()[1]
    (repo / "a.txt").write_text("one and a bit\n")

    after = _run(f'source "{LIB}"; tree_state "{repo}"', repo)
    kind, tree = after.split()

    assert kind == "dirty"
    assert tree != before


def test_an_untracked_file_is_not_a_change_to_the_commit(repo: Path):
    # A scratch driver in the tree is not part of the commit; a new file that
    # matters is one somebody staged, and staging shows up as dirty.
    (repo / "scratch.cjs").write_text("// local only\n")
    out = _run(f'source "{LIB}"; tree_state "{repo}"', repo)
    assert out.split()[0] == "clean"


def test_the_same_commit_hashes_the_same_from_anywhere(repo: Path):
    from_backend = _run(f'source "{LIB}"; tree_hash "{repo}"', BACKEND)
    from_tmp = _run(f'source "{LIB}"; tree_hash "{repo}"', Path("/tmp"))
    assert from_backend == from_tmp


def test_the_gate_refuses_a_dirty_tree_before_it_runs_anything(tmp_path: Path):
    # The end-to-end half: a real gate.sh, a real git repo, one uncommitted edit.
    # It must say so in its verdict and stop - no Postgres, no pytest, no claim
    # about a commit.
    backend = tmp_path / "crm_backend"
    (backend / "ops").mkdir(parents=True)
    for name in ("gate.sh", "gate_lib.sh"):
        (backend / "ops" / name).write_text((BACKEND / "ops" / name).read_text())
    (backend / "tests").mkdir()
    (backend / "tests" / "test_nothing.py").write_text("def test_ok():\n    assert True\n")

    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "tree")
    (backend / "ops" / "gate_lib.sh").write_text((BACKEND / "ops" / "gate_lib.sh").read_text() + "\n# local edit\n")

    result_file = tmp_path / "verdict.txt"
    result = subprocess.run(
        ["bash", "ops/gate.sh"],
        cwd=str(backend),
        capture_output=True,
        text=True,
        env={
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "GATE_RESULT": str(result_file),
            "GATE_LOG": str(tmp_path / "gate.log"),
            "GATE_STATE_DIR": str(tmp_path / "state"),
            # Its own lock. A gate started by a test is not a second gate on the
            # same database, and without this it would be refused by the
            # one-at-a-time lock instead of reaching the check under test.
            "GATE_LOCK": str(tmp_path / "gate.lock"),
        },
        timeout=60,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    verdict = result_file.read_text()
    assert "the working tree is not" in verdict
    assert "gate_lib.sh" in verdict
    assert "TREE=" in verdict
