# tests/unit/test_no_raw_html.py
"""
The client never turns a string into markup.

Customer text - a contact name, a message body, a template someone wrote -
reaches React as a value, and React escapes values. The one way that stops being
true is a deliberate escape hatch, so this test fails when one appears:

- dangerouslySetInnerHTML, which is the documented way to inject markup
- an innerHTML assignment
- eval or new Function, which turn a string into code

Each is a decision that should be argued for in a review, not added quietly.
"""

from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "crm_frontend" / "src"

FORBIDDEN = (
    "dangerouslySetInnerHTML",
    ".innerHTML",
    "eval(",
    "new Function(",
)


def test_the_client_has_no_markup_escape_hatch():
    offenders = []
    for path in SRC.rglob("*"):
        if not path.is_file() or path.suffix not in {".ts", ".tsx", ".js", ".jsx"}:
            continue
        source = path.read_text()
        for pattern in FORBIDDEN:
            if pattern in source:
                offenders.append(f"{path.relative_to(SRC)}: {pattern}")
    assert offenders == [], "raw HTML in the client: " + ", ".join(offenders)
