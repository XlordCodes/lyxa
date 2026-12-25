# A resumed gate is a restart, not a continuation
#
# The class: a verdict built on state from a different attempt. The gate named
# its database for the sha and reused it on the next attempt, along with markers
# saying which slices had passed. When a run was killed, the next attempt
# reported the dead attempt's slices as green without re-running them, and the
# slices it did run saw rows the dead attempt had written.
#
# Two tests failed that way in one afternoon: one seeds a fixed message id and
# hit its own row from the earlier attempt, one asserts a table is empty and
# found a row. Neither was about the tree, and a green built the same way would
# have been no more true.
#
# So the gate asks whether this attempt continues an earlier one, and if it does
# it drops the database and forgets the markers. These tests hold the decision
# and the wiring.

import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
LIB = BACKEND / "ops" / "gate_lib.sh"
GATE = BACKEND / "ops" / "gate.sh"


def _plan(state: Path, db: str = "crm_gate_abc1234", db_exists: str = "no") -> str:
    result = subprocess.run(
        ["bash", "-c", f'source "{LIB}"; resume_plan "{state}" "{db}" "{db_exists}"'],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_a_state_dir_that_does_not_exist_is_a_fresh_run(tmp_path: Path):
    assert _plan(tmp_path / "never-created") == "fresh crm_gate_abc1234"


def test_an_empty_state_dir_is_a_fresh_run(tmp_path: Path):
    state = tmp_path / "state"
    state.mkdir()
    assert _plan(state) == "fresh crm_gate_abc1234"


def test_a_marker_from_an_earlier_attempt_makes_it_a_restart(tmp_path: Path):
    state = tmp_path / "state"
    state.mkdir()
    (state / "slice-0.ok").write_text("")
    assert _plan(state) == "restart crm_gate_abc1234"


def test_a_migration_marker_alone_is_enough_to_restart(tmp_path: Path):
    # migrated means an earlier attempt got as far as the database, so its rows
    # are in there whether or not a slice finished.
    state = tmp_path / "state"
    state.mkdir()
    (state / "migrated").write_text("")
    assert _plan(state) == "restart crm_gate_abc1234"


def test_a_database_left_by_an_attempt_at_another_chunk_count_is_a_restart(tmp_path: Path):
    # The state directory is named for the sha and the chunk count; the database
    # only for the sha. A run killed at six chunks leaves its rows in a database
    # that a run at forty chunks finds, and its markers somewhere the forty-chunk
    # run never looks. Calling that fresh reuses the dead attempt's rows, which is
    # the failure this decision exists to prevent.
    assert _plan(tmp_path / "never-created", db_exists="yes") == "restart crm_gate_abc1234"


def test_neither_markers_nor_a_database_is_a_fresh_run(tmp_path: Path):
    assert _plan(tmp_path / "never-created", db_exists="no") == "fresh crm_gate_abc1234"


def test_the_gate_asks_about_the_database_as_well_as_the_markers():
    # A source check, and named as one: the decision above is only worth anything
    # if the gate tells it whether the database is there.
    script = GATE.read_text()
    assert 'resume_plan "$STATE" "$DB" "$db_present"' in script
    assert script.index("db_present=yes") < script.index("resume_plan")


def test_the_gate_asks_before_it_creates_the_database_and_drops_it_on_restart():
    # A source check, and named as one: the decision above is only worth
    # anything if the gate asks it before it opens the database, and drops that
    # database when the answer is restart.
    script = GATE.read_text()
    ask = script.index("resume_plan")
    create = script.index("CREATE DATABASE")
    assert ask < create
    restart = script[ask:create]
    assert "DROP DATABASE IF EXISTS $DB WITH (FORCE)" in restart
    # Every state directory for this sha goes with the database: markers for a
    # database that no longer exists would make the next attempt at another
    # chunk count call a restart a continuation.
    assert 'rm -rf "${GATE_STATE_DIR:-/tmp/gate-state}/$SHA-c"* "$STATE"' in restart
