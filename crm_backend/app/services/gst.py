# app/services/gst.py
"""
The GSTIN rules that can be checked without asking anybody.

A GSTIN is 15 characters: a two-digit state code, a ten-character PAN, an entity
number, a fixed Z, and a check character. Two of those are checkable here and
one is not:

- **The shape** is a pattern, so a value that cannot be a GSTIN is refused at
  entry rather than printed on a tax invoice.
- **The state prefix** must agree with the address state. A GSTIN starting 29 on
  a customer in Tamil Nadu is one of the two being wrong, and the document
  carries both.
- **The check character** is deliberately not verified. The research pass did
  not establish that anyone enforces it, and a rule invented here would refuse
  real GSTINs for a reason nobody could explain.

Validation is a refusal with a sentence, because the alternative is a tax
invoice that a buyer's accountant rejects a month later.
"""

from app.core.errors import Refusal
import re
from typing import Optional

#: The state and union-territory codes a GSTIN can start with.
STATE_CODES = {
    "01", "02", "03", "04", "05", "06", "07", "08", "09", "10",
    "11", "12", "13", "14", "15", "16", "17", "18", "19", "20",
    "21", "22", "23", "24", "26", "27", "29", "30", "31", "32",
    "33", "34", "35", "36", "37", "38", "97",
}

#: 2 digits, 5 letters, 4 digits, 1 letter, 1 alphanumeric, Z, 1 alphanumeric.
GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def validate_gstin(value: Optional[str], state_code: Optional[str] = None) -> Optional[str]:
    """
    Return the GSTIN as stored, or refuse it with a sentence.

    ``state_code`` is the address state, when one is known. It is checked
    against the prefix because a document that carries both and disagrees with
    itself is worse than one that carries neither.
    """
    if value is None:
        return None

    cleaned = value.strip().upper()
    if not cleaned:
        return None

    if len(cleaned) != 15:
        raise Refusal(f"A GSTIN is 15 characters; '{value}' is {len(cleaned)}.")

    if not GSTIN_PATTERN.match(cleaned):
        raise Refusal(
            f"'{value}' is not shaped like a GSTIN. It is two state digits, five letters, "
            "four digits, a letter, a digit or letter, a Z, and a check character."
        )

    prefix = cleaned[:2]
    if prefix not in STATE_CODES:
        raise Refusal(f"'{prefix}' is not a GST state code, so '{value}' cannot be a GSTIN.")

    if state_code and prefix != str(state_code).strip():
        raise Refusal(
            f"This GSTIN starts with state code {prefix}, but the address is in state "
            f"{state_code}. One of the two is wrong."
        )

    return cleaned
