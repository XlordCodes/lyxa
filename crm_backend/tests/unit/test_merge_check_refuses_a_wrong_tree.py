# tests/unit/test_merge_check_refuses_a_wrong_tree.py
"""
The merge guard refuses the trees it is meant to refuse.

A gate run printed BRANCH=main while it was testing a feature branch, and the
only reason nothing wrong was merged is that every push had named the branch by
hand. A habit is not a guard, so ops/merge_check.sh compares the verdicts with
the head being merged and exits non-zero when they disagree.

These tests drive the script against verdict files written on the spot. They are
about the refusals: a guard that only ever passes is decoration.
"""

import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
SCRIPT = BACKEND / "ops" / "merge_check.sh"

SHA = "abc1234"
TREE = "f" * 64
BRANCH = "feat/saved-views"


def _run(tmp_path: Path, gate: str, harness: str, sha: str = SHA, branch: str = BRANCH):
    gate_file = tmp_path / "gate.txt"
    harness_file = tmp_path / "harness.txt"
    gate_file.write_text(gate)
    harness_file.write_text(harness)
    return subprocess.run(
        ["bash", str(SCRIPT), sha, branch],
        capture_output=True,
        text=True,
        env={
            "PATH": "/usr/bin:/bin",
            "GATE_RESULT": str(gate_file),
            "HARNESS_VERDICT": str(harness_file),
        },
    )


def _gate(sha: str = SHA, tree: str = TREE, branch: str = BRANCH) -> str:
    return (
        f"VERDICT DONE GREEN {sha} 31 passed\n"
        f"SHA={sha} TREE={tree} BRANCH={branch}\n"
    )


def _harness(sha: str = SHA, tree: str = TREE) -> str:
    return f"running screens\ngreen {sha} {tree}\ndone 13:11:11\n"


def test_the_right_pair_passes(tmp_path):
    done = _run(tmp_path, _gate(), _harness())
    assert done.returncode == 0, done.stderr
    assert "MERGE OK" in done.stdout


def test_a_gate_that_tested_another_branch_is_refused(tmp_path):
    """The accident this exists for: BRANCH=main on a feature-branch run."""
    done = _run(tmp_path, _gate(branch="main"), _harness())
    assert done.returncode != 0
    assert "tested branch 'main'" in done.stderr


def test_a_gate_for_another_sha_is_refused(tmp_path):
    done = _run(tmp_path, _gate(sha="9999999"), _harness())
    assert done.returncode != 0
    assert "did not report GREEN for abc1234" in done.stderr


def test_a_harness_for_another_sha_is_refused(tmp_path):
    done = _run(tmp_path, _gate(), _harness(sha="9999999"))
    assert done.returncode != 0
    assert "the harness tested 9999999" in done.stderr


def test_a_harness_that_says_red_is_refused(tmp_path):
    done = _run(tmp_path, _gate(), f"red {SHA} {TREE}\n")
    assert done.returncode != 0
    assert "the harness said" in done.stderr


def test_two_verdicts_about_different_trees_are_refused(tmp_path):
    done = _run(tmp_path, _gate(), _harness(tree="e" * 64))
    assert done.returncode != 0
    assert "disagree about the tree" in done.stderr


def test_a_missing_verdict_is_refused(tmp_path):
    done = _run(tmp_path, "", _harness())
    assert done.returncode != 0
    assert "no gate verdict" in done.stderr
