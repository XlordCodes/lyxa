# app/services/gst_identity.py
"""
A GSTIN, checked the way the form should check it.

The shape is fifteen characters: two digits of state code, a ten-character PAN,
the entity number, the letter Z, and a check character. The check character is
the part worth computing: a transposed pair of digits passes every shape check
and fails this one, and a GSTIN that is wrong by a transposition prints on every
invoice the workspace sends.

The algorithm is the one GST publishes: the first fourteen characters are read
as base 36, each is multiplied by 1 or 2 alternating from the first, and each
product is reduced by adding its quotient and remainder on division by 36. The
check character makes the total a multiple of 36.
"""

import re
from typing import Optional

from app.services.gst_states import STATE_NAMES

#: 22AAAAA0000A1Z5 - the published shape.
GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")

_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def normalise_gstin(value: Optional[str]) -> Optional[str]:
    """Upper-case and strip. The same GSTIN typed in lower case is the same GSTIN."""
    if value is None:
        return None
    cleaned = value.strip().upper()
    return cleaned or None


def _check_character(first_fourteen: str) -> str:
    total = 0
    for position, character in enumerate(first_fourteen):
        value = _ALPHABET.index(character)
        product = value * (2 if position % 2 else 1)
        total += product // 36 + product % 36
    return _ALPHABET[(36 - total % 36) % 36]


def gstin_problem(value: Optional[str]) -> Optional[str]:
    """
    What is wrong with this GSTIN, or None when nothing is.

    A sentence rather than a boolean: this string ends up on documents a buyer
    keeps, and "invalid GSTIN" does not tell anybody which character to fix.
    """
    if not value:
        return "A GSTIN is required before this workspace can issue an invoice."
    candidate = normalise_gstin(value)
    if len(candidate) != 15:
        return f"A GSTIN is 15 characters; this one is {len(candidate)}."
    if not GSTIN_PATTERN.match(candidate):
        return (
            "A GSTIN is two digits of state code, five letters, four digits, a letter, "
            "an alphanumeric, the letter Z, and a check character."
        )
    state = candidate[:2]
    if state not in STATE_NAMES:
        return f"{state} is not a GST state code."
    expected = _check_character(candidate[:14])
    if candidate[14] != expected:
        return (
            "The last character of a GSTIN is a check digit and this one does not match "
            f"the rest; it should be {expected}. Check for a transposed pair."
        )
    return None


def state_code_problem(value: Optional[str]) -> Optional[str]:
    """What is wrong with this state code, or None when nothing is."""
    if not value:
        return "A state is required before this workspace can issue an invoice."
    code = value.strip()
    if code not in STATE_NAMES:
        return f"{code} is not a GST state code."
    return None


def postal_address_problem(line1: Optional[str], city: Optional[str], postal_code: Optional[str]) -> Optional[str]:
    """
    The postal address, checked as one thing.

    Rule 46 wants the supplier's address on the document, and half an address is
    worse than none: it prints a document that looks complete and is not. So the
    three parts are required together, and the PIN is checked as a PIN.
    """
    missing = [
        name
        for name, value in (
            ("street address", line1),
            ("city", city),
            ("PIN code", postal_code),
        )
        if not (value or "").strip()
    ]
    if missing:
        return f"An address needs a {', a '.join(missing)} before this workspace can issue an invoice."
    pin = (postal_code or "").strip()
    if not re.fullmatch(r"[1-9][0-9]{5}", pin):
        return "A PIN code is six digits and does not start with zero."
    return None
