# tests/unit/test_before_push_refuses_a_stale_artifact.py
"""
The pre-push guard refuses a push whose generated files are out of date.

Four generated files have cost a full gate cycle each, more than once, and every
one of them was fixed by running a command. That belongs before the push, where
it takes seconds - but only if the guard actually refuses.

The generators are stubbed here: a stub `node` and a stub Python that succeed and
touch nothing, so the test is about the comparison and the refusal, which is
where the bug would be. The real generators are exercised by the gate.
"""

import os
import stat
import subprocess
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
SCRIPT = BACKEND / "ops" / "before_push.sh"
HOOK_INSTALLER = BACKEND / "ops" / "install_hooks.sh"


def _stub(path: Path, name: str) -> None:
    """A generator that produces the file the fixture has committed."""
    path.mkdir(parents=True, exist_ok=True)
    exe = path / name
    exe.write_text('#!/bin/bash\necho "GET /a"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)


def _repo(tmp_path: Path, stale: bool) -> Path:
    repo = tmp_path / "repo"
    (repo / "crm_backend" / "ops").mkdir(parents=True)
    (repo / "crm_frontend" / "docs").mkdir(parents=True)
    (repo / "crm_frontend" / "node_modules").mkdir(parents=True)
    (repo / "docs").mkdir(parents=True)
    for name in ("before_push.sh",):
        (repo / "crm_backend" / "ops" / name).write_text((BACKEND / "ops" / name).read_text())
    (repo / "crm_frontend" / "docs" / "action-inventory.json").write_text("{}\n")
    (repo / "crm_frontend" / "docs" / "action-inventory.md").write_text("report\n")
    (repo / "crm_backend" / "ops" / "write_routes.txt").write_text("GET /a\n")
    (repo / "crm_backend" / "ops" / "all_routes.txt").write_text("GET /a\n")
    (repo / "docs" / "role-matrix.md").write_text("matrix\n")

    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True, env={**os.environ, **env})
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "tree"], cwd=repo, check=True, env={**os.environ, **env})

    if stale:
        # A committed artifact that the source no longer produces. The stubs
        # "regenerate" nothing, so it stays stale and the guard must see it.
        (repo / "crm_backend" / "ops" / "all_routes.txt").write_text("GET /a\nGET /invented\n")
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "stale artifact"], cwd=repo, check=True, env={**os.environ, **env})
        # Now the working tree matches HEAD, so make the source produce less:
        (repo / "crm_backend" / "ops" / "all_routes.txt").write_text("GET /a\n")
    return repo


def _run(repo: Path, tmp_path: Path):
    stubs = tmp_path / "stubs"
    _stub(stubs, "node")
    _stub(stubs, "python")
    return subprocess.run(
        ["bash", str(repo / "crm_backend" / "ops" / "before_push.sh")],
        cwd=repo,
        capture_output=True,
        text=True,
        env={
            "PATH": f"{stubs}:/usr/bin:/bin",
            "PYTHON": str(stubs / "python"),
            "DATABASE_URL": "postgresql://stub/stub",
            "BEFORE_PUSH_PYTHONPATH": str(stubs),
            "HOME": str(tmp_path),
        },
    )


def test_a_current_tree_passes(tmp_path):
    done = _run(_repo(tmp_path, stale=False), tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "nothing stale" in done.stdout


def test_a_stale_artifact_is_refused_and_named(tmp_path):
    done = _run(_repo(tmp_path, stale=True), tmp_path)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "PUSH REFUSED" in done.stdout
    assert "all_routes.txt" in done.stdout


def test_a_generator_that_cannot_run_is_named_not_silently_skipped(tmp_path):
    """
    The guard checks what it can and says what it could not.

    It does not refuse a push because a box has no database - the gate is the
    backstop for that - but it must not report a clean sweep either. "Nothing
    stale" printed beside an unmentioned generator is the kind of pass that
    teaches people to trust a check that did not run.
    """
    repo = _repo(tmp_path, stale=False)
    done = subprocess.run(
        ["bash", str(repo / "crm_backend" / "ops" / "before_push.sh")],
        cwd=repo,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "PYTHON": "/nonexistent/python", "HOME": str(tmp_path)},
    )
    assert "could not" in done.stdout
    assert "lines above name which" in done.stdout, (
        "the guard claimed a clean sweep while a generator never ran: " + done.stdout
    )


def test_the_hook_installer_points_git_at_the_repo_hooks():
    """The guard is only a guard if it runs without being remembered."""
    text = HOOK_INSTALLER.read_text()
    assert "core.hooksPath .githooks" in text
    assert "pre-push" in text
