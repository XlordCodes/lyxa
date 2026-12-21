# tests/unit/test_nothing_a_person_reads_says_northstar.py
"""
The old name is gone from everything a person reads.

The rename landed in the product's own words first, and four strings were left
saying the old name because they were storage and provider identity. They have
since been renamed too, with their data moved. This is the check that stops one
coming back: it reads the files a person's screen is built from and the words
the server sends, and fails on the old name.

Not scanned, and why: `ops/move_storage_root.py` and the migration name the old
path and the old tag on purpose - they are what finds and moves the old thing -
and this file names it to say what it forbids.
"""

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent

#: Where a person's words live: the screens, the server's templates and the
#: assistant's own instructions.
SCANNED = [
    REPO / "crm_frontend" / "src",
    REPO / "crm_frontend" / "index.html",
    BACKEND / "app" / "templates",
    BACKEND / "app" / "services" / "ai_prompts.py",
    BACKEND / "README.md",
    REPO / "README.md",
]

OLD = "northstar"
SUFFIXES = {".tsx", ".ts", ".html", ".css", ".md", ".py", ".json"}


def _files():
    for target in SCANNED:
        if target.is_file():
            yield target
        elif target.exists():
            for path in target.rglob("*"):
                if path.is_file() and path.suffix in SUFFIXES and "node_modules" not in path.parts:
                    yield path


def test_nothing_a_person_reads_says_the_old_name():
    offenders = []
    for path in _files():
        for number, line in enumerate(path.read_text(errors="ignore").splitlines(), start=1):
            if OLD in line.lower():
                offenders.append(f"{path.relative_to(REPO)}:{number}: {line.strip()[:120]}")
    assert not offenders, (
        "the old product name is back in something a person reads:\n" + "\n".join(offenders)
    )
