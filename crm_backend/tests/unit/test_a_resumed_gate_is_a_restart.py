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


def _plan(state: Path, db: str = "crm_gate_abc1234") -> str:
    result = subprocess.run(
        ["bash", "-c", f'source "{LIB}"; resume_plan "{state}" "{db}"'],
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
    assert 'rm -rf "$STATE"' in restart
