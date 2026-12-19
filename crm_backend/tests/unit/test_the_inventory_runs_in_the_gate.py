# tests/unit/test_the_inventory_runs_in_the_gate.py
"""
The inventory is a build that fails, not a report somebody remembers to read.

The complaint that started this was a logout button with nothing behind it, and
no build that noticed. A generator that writes a page nobody opens answers that
complaint in the same way a comment does, so the two things pinned here are that
the check runs against this tree and that a control with nothing behind it turns
it red.

The planted control is written into the frontend's own source for the length of
one check and removed in a finally: the scanner reads that directory, so a
fixture elsewhere would prove nothing about the thing that runs in the gate.
"""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # crm_backend/
FRONTEND = ROOT.parent / "crm_frontend"
SCRIPT = FRONTEND / "scripts" / "action-inventory.mjs"
PLANT = FRONTEND / "src" / "components" / "__planted_probe.tsx"

PLANTED = """// Planted by tests/unit/test_the_inventory_runs_in_the_gate.py. It is a control
// with a handler that reaches a route this app does not serve, which is the
// shape of the bug the inventory exists to catch.
import api from '@/lib/api';

export function PlantedProbe() {
  const go = async () => {
    await api.post('/v1/api/does-not-exist');
  };
  return <button onClick={go}>Do the thing</button>;
}
"""


def _check():
    return subprocess.run(
        ["node", str(SCRIPT), "--check"],
        cwd=FRONTEND,
        capture_output=True,
        text=True,
    )


def test_the_tree_as_it_stands_has_every_control_accounted_for():
    result = _check()
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_control_that_reaches_a_route_we_do_not_serve_turns_the_check_red():
    PLANT.write_text(PLANTED)
    try:
        result = _check()
    finally:
        PLANT.unlink()

    assert result.returncode != 0, "a control calling an unserved route passed the check"
    assert "planted_probe" in result.stdout
    assert "does-not-exist" in result.stdout
