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


def _decision(
    db: str,
    current: str,
    age: str,
    state_age: str = "none",
    marker: str = "no",
    floor: int = 86400,
    week: int = 604800,
) -> str:
    result = subprocess.run(
        [
            "bash",
            "-c",
            f'source "{LIB}"; GATE_ORPHAN_MIN_AGE_SECONDS={floor} '
            f"GATE_ORPHAN_RED_STATE_MIN_AGE_SECONDS={week} "
            f'gate_database_decision "{db}" "{current}" "{age}" "{state_age}" "{marker}"',
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_a_database_no_state_directory_claims_and_old_enough_is_dropped():
    assert _decision("crm_gate_abc1234", "fff9999", "90000") == "drop"


def test_the_run_holding_the_lock_is_never_touched():
    assert _decision("crm_gate_abc1234", "abc1234", "9000000").startswith("keep:")


def test_nothing_younger_than_the_day_floor_is_dropped():
    # A run that has created its database but not yet its state directory is the
    # race this floor exists for.
    assert _decision("crm_gate_abc1234", "fff9999", "60").startswith("keep:")


def test_an_age_nobody_can_establish_is_kept():
    assert _decision("crm_gate_abc1234", "fff9999", "unknown").startswith("keep:")


def test_a_database_that_is_not_a_gate_database_is_kept():
    assert _decision("crm_phone_1218", "fff9999", "9000000").startswith("keep:")


def test_a_fresh_state_directory_with_no_verdict_survives():
    # The gap case: a red run killed between deciding it was red and writing its
    # marker looks exactly like a killed run. Inside the week it must survive.
    assert _decision("crm_gate_abc1234", "fff9999", "9000000", "3600", "no").startswith("keep:")


def test_the_same_directory_past_the_week_is_collected():
    # And the same shape, aged past the week, is exactly what the rule is for: if
    # nobody came back to a failed run in seven days, nobody was coming.
    assert _decision("crm_gate_abc1234", "fff9999", "9000000", "700000", "no") == "drop"


def test_a_state_directory_with_a_verdict_is_kept_however_old():
    # A red run keeps its database on purpose, because somebody reads it.
    assert _decision("crm_gate_abc1234", "fff9999", "90000000", "90000000", "yes").startswith(
        "keep:"
    )


def test_the_script_reads_the_state_directory_at_any_chunk_count():
    script = SWEEP.read_text()
    assert '"$STATE_ROOT/$sha-c"*' in script
    assert '[ -f "$dir/red" ]' in script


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


# --- the databases the suite provisions, one per pytest process ---------------
#
# Same artifact, same rule: a full migrated schema nobody will resume. They are
# created once per pytest process rather than once per sha, so the pile grows
# faster than the gate's own, and the age is in the name rather than in the
# cluster - `<base>_r<pid>_<unix-ts>`.


def test_a_test_database_older_than_the_floor_is_swept():
    """Two days old, no state directory: nothing is going to resume it."""
    assert _decision("crm_phone_1218_r1022_1700000000", "abc1234", "172800") == "drop"


def test_a_test_database_younger_than_the_floor_is_kept():
    """A run in progress has a recent timestamp in its name, and that is the only
    thing standing between the sweep and somebody's live test run."""
    assert "younger" in _decision("crm_phone_1218_r1022_1700000000", "abc1234", "600")


def test_a_test_database_with_an_unreadable_age_is_kept():
    """No timestamp parsed means no age, and an age nobody can establish is not an
    age: guessing is how a sweep takes something a person still wanted."""
    assert "age unknown" in _decision("crm_phone_1218_r1022_1700000000", "abc1234", "unknown")


def test_a_database_that_is_neither_is_never_touched():
    assert "not a gate database" in _decision("crm_phone_1218", "abc1234", "999999")
    assert "not a gate database" in _decision("postgres", "abc1234", "999999")
