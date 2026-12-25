# A swept gate database is one nobody can resume
#
# The class: a cleanup that cannot tell an artifact somebody wants from one
# nobody will ever look at again. The gate leaves its database behind when a run
# is killed - and when a run goes red, on purpose, because that is what a person
# inspects. Sixty-four had piled up before anybody counted: each a full migrated
# schema with customer-shaped rows in it, which is a retention question as much as
# housekeeping.
#
# The sweep's rule is "no state directory for that sha, so nothing will ever
# resume it", and these tests pin the four conditions that stop the rule from
# eating something a person still wants. The first of them is the invariant the
# whole rule rests on: a red run keeps its state directory. If that ever stopped
# being true, "no directory" would stop meaning "nobody wants this", and the sweep
# would delete the artifact somebody meant to look at.

import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
LIB = BACKEND / "ops" / "gate_lib.sh"
GATE = BACKEND / "ops" / "gate.sh"
SWEEP = BACKEND / "ops" / "sweep_gate_databases.sh"


def _decision(db: str, current: str, age: str, state_root: Path, floor: int = 86400) -> str:
    result = subprocess.run(
        [
            "bash",
            "-c",
            f'source "{LIB}"; GATE_ORPHAN_MIN_AGE_SECONDS={floor} '
            f'gate_database_decision "{db}" "{current}" "{age}" "{state_root}"',
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_a_database_no_state_directory_claims_and_old_enough_is_dropped(tmp_path: Path):
    assert _decision("crm_gate_abc1234", "fff9999", "90000", tmp_path) == "drop"


def test_the_run_holding_the_lock_is_never_touched(tmp_path: Path):
    assert _decision("crm_gate_abc1234", "abc1234", "9000000", tmp_path).startswith("keep:")


def test_a_state_directory_at_any_chunk_count_still_claims_it(tmp_path: Path):
    # The state directory is named for the sha and the chunks, so the claim is
    # read as a pattern: a run at any chunk count could still resume this.
    (tmp_path / "abc1234-c6").mkdir()
    assert _decision("crm_gate_abc1234", "fff9999", "9000000", tmp_path).startswith("keep:")


def test_nothing_younger_than_the_floor_is_dropped(tmp_path: Path):
    # A run that has created its database but not yet its state directory is the
    # race this floor exists for.
    assert _decision("crm_gate_abc1234", "fff9999", "60", tmp_path).startswith("keep:")


def test_an_age_nobody_can_establish_is_kept(tmp_path: Path):
    assert _decision("crm_gate_abc1234", "fff9999", "unknown", tmp_path).startswith("keep:")


def test_a_database_that_is_not_a_gate_database_is_kept(tmp_path: Path):
    assert _decision("crm_phone_1218", "fff9999", "9000000", tmp_path).startswith("keep:")


def test_a_red_run_keeps_its_state_directory_and_its_database():
    # The invariant the sweep's rule depends on. A red verdict keeps both, because
    # the database is what somebody reads to find out why it failed.
    script = GATE.read_text()
    red = script.index('if [ -n "$FAILED_IDS" ]; then')
    end = script.index("exit 1", red)
    branch = script[red:end]
    assert "rm -rf" not in branch
    assert "DROP DATABASE" not in branch


def test_the_gate_sweeps_after_it_takes_the_lock_and_before_it_makes_its_own():
    script = GATE.read_text()
    lock = script.index("flock -n 9")
    sweep = script.index("sweep_gate_databases.sh")
    create = script.index("CREATE DATABASE")
    assert lock < sweep < create
    assert 'sweep_gate_databases.sh" "$SHA" apply' in script


def test_the_sweep_reports_the_rows_it_destroys():
    # A sweep that says only "dropped nine databases" cannot be audited
    # afterwards, and these hold customer-shaped rows.
    script = SWEEP.read_text()
    assert "n_live_tup" in script
    assert "rows" in script
    assert "dry-run" in script and "apply" in script
