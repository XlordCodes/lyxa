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

# ---------------------------------------------------------------------------
# The reasons are facts too
# ---------------------------------------------------------------------------

import json
import re

ALLOW = FRONTEND / "docs" / "action-inventory-allow.json"
LABELS = FRONTEND / "docs" / "action-inventory-labels.md"
REPORT = FRONTEND / "docs" / "action-inventory.json"
ROUTES = ROOT / "ops" / "all_routes.txt"

#: A route written in a sentence, the way the reasons write them.
CITED = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[A-Za-z0-9_/{}.\-]+)")


def _shape(path: str) -> str:
    """A path reduced to what it says about the app, not about its parameter names."""
    path = path.split("?", 1)[0]
    path = path.replace("/v1/api", "")
    return re.sub(r"\{[^}]*\}", "{}", path)


def _served() -> set:
    shapes = set()
    for line in ROUTES.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        verb, _, path = line.partition(" ")
        shapes.add(f"{verb.upper()} {_shape(path)}")
    return shapes


def test_every_route_a_reason_cites_is_a_route_this_app_serves():
    """
    A reason that names an endpoint is a claim, and a wrong one teaches the next
    reader to trust a wrong fact. One of them said the inbox composer's send
    reaches POST /messages; the panel it was about sends the invoice document
    through POST /finance/invoices/{id}/send-document, which is inventoried as
    its own control two hundred lines down.

    So every route a reason names has to be in the table generated from
    app.routes. Red before the fix: that one sentence cited a route that does not
    exist, and this test names it.
    """
    allow = json.loads(ALLOW.read_text())
    served = _served()
    wrong = []
    for key, reason in allow.items():
        for verb, path in CITED.findall(reason):
            # A reason is a sentence: the full stop after a route is not part of it.
            path = path.rstrip(".,;:")
            if f"{verb} {_shape(path)}" not in served:
                wrong.append(f"{key}: {verb} {path}")
    assert not wrong, "a reason cites a route the app does not serve:\n" + "\n".join(wrong)


def test_every_audited_label_has_its_reason_written_down():
    """
    The label audit found eighteen controls whose label promises work and which
    reach no endpoint. All eighteen were inventoried with the default sentence -
    "changes only what is on the screen" - which is true and useless: those are
    exactly the ones a person would question.

    The list of eighteen lives in docs/action-inventory-labels.md. This reads
    that table and requires a written reason in the allow file for every row, so
    the answer lives where a reader looks rather than in a doc that can drift.
    """
    allow = json.loads(ALLOW.read_text())

    rows = []
    in_list = False
    for line in LABELS.read_text().splitlines():
        if line.startswith("## The list"):
            in_list = True
            continue
        if in_list and line.startswith("## "):
            break
        if in_list and line.startswith("| ") and " - " in line:
            cell = line.split("|")[1].strip()
            if cell.startswith("---") or cell == "Control":
                continue
            component, _, label = cell.partition(" - ")
            rows.append((component.strip(), re.sub(r"\s*\(.*\)$", "", label.strip())))
    assert len(rows) >= 18, f"the label list parsed to {len(rows)} rows: it should be every audited control"

    sources = {path.stem: path for path in (FRONTEND / "src").rglob("*.tsx")}
    missing = []
    for component, label in rows:
        source = sources.get(component)
        if source is None:
            missing.append(f"{component} - {label}: no {component}.tsx in the frontend")
            continue
        key = f"{source.relative_to(FRONTEND).as_posix()}|{label}"
        if key not in allow:
            missing.append(f"{key}: no written reason")
    assert not missing, "audited controls with no written reason:\n" + "\n".join(missing)


def test_the_committed_report_is_the_report_the_source_produces():
    """
    docs/action-inventory.json and .md are committed, and nothing pinned them.

    They are the answer a reader opens - the file, the line, the label, the
    endpoint, the reason - so a report left behind by an older tree is a page
    that describes code nobody is running. This regenerates both and compares,
    then puts the committed bytes back whatever happened.
    """
    doc = FRONTEND / "docs" / "action-inventory.md"
    before = {path: path.read_bytes() for path in (REPORT, doc)}
    try:
        written = subprocess.run(
            ["node", str(SCRIPT)], cwd=FRONTEND, capture_output=True, text=True
        )
        assert written.returncode == 0, written.stderr[-2000:]
        for path, original in before.items():
            assert path.read_bytes() == original, (
                f"{path.name} is not what the source produces: run node scripts/action-inventory.mjs"
            )
    finally:
        for path, original in before.items():
            path.write_bytes(original)
