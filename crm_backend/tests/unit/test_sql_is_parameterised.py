# tests/unit/test_sql_is_parameterised.py
"""
No query is assembled by pasting values into a string.

The behavioural test (tests/integration/test_injection_sql.py) proves the API
treats a quote as a quote. This one keeps it that way: it reads the source and
fails on an f-string passed to text() or execute(), which is how a value ends up
inside a statement in the first place.

A multi-line text block with bound parameters is fine and common here; what
this looks for is a value spliced into the statement with an f-string, which is
how injection starts.
"""

from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"

PATTERNS = ('text(f"', "text(f'", 'execute(f"', "execute(f'")


def test_no_query_is_built_from_an_f_string():
    offenders = []
    for path in APP.rglob("*.py"):
        relative = path.relative_to(APP).as_posix()
        source = path.read_text()
        for pattern in PATTERNS:
            if pattern in source:
                offenders.append(f"{relative}: {pattern}")
    assert offenders == [], "SQL assembled from a string: " + ", ".join(offenders)
