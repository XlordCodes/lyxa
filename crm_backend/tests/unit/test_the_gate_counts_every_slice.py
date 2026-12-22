# tests/unit/test_the_gate_counts_every_slice.py
"""
The class this covers: **a guard that reports a number that is true-looking and
not true.**

The gate's green verdict reported the last "N passed" line in its log, which is
the last slice's count. A run of 2,149 tests printed "3 passed" and called
itself green, and every green verdict this build merged on carried that number.
Nobody noticed because the number was never zero and never looked wrong.

`ops/count_slice_passes.sh` is the counting the gate now uses: each slice on its
own, summed, with a slice that reports no count named rather than added as zero.
Its own self-test covers the shapes a slice can print; this runs the same script
from the suite so a change to it is checked by pytest as well.
"""

import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
SCRIPT = BACKEND / "ops" / "count_slice_passes.sh"


def _run(args):
    return subprocess.run(
        ["bash", str(SCRIPT), *args], capture_output=True, text=True, cwd=str(BACKEND)
    )


def test_the_scripts_own_self_test_passes():
    result = _run(["--self-test"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "self-test passed" in result.stdout


def test_the_total_is_every_slice_not_the_last_one(tmp_path):
    log = tmp_path / "gate.log"
    log.write_text(
        "--- slice 0: 7 files ---\n86 passed in 8.36s\n"
        "--- slice 1: 7 files ---\n247 passed in 30.10s\n"
        "--- slice 2: 3 files ---\n9 passed in 1.00s\n"
    )

    result = _run([str(log)])

    assert result.returncode == 0, result.stderr
    assert "TOTAL=342" in result.stdout
    assert "COUNTED=3" in result.stdout
    assert "UNCOUNTED=-" in result.stdout


def test_a_slice_that_reports_no_count_is_named_not_dropped(tmp_path):
    """
    The case that would make a sum lie: a slice that collected nothing, or one
    that only built something, prints no "N passed". Added as zero it vanishes
    from the number; named, the verdict says so.
    """
    log = tmp_path / "gate.log"
    log.write_text(
        "--- slice 0: 7 files ---\n12 passed in 1.00s\n"
        "--- slice 1: 1 files ---\nno tests ran in 0.01s\n"
    )

    result = _run([str(log)])

    assert "TOTAL=12" in result.stdout
    assert "SLICES=2" in result.stdout
    assert "UNCOUNTED=1" in result.stdout, "the slice with no count is named"
