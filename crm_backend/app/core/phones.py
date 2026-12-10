# app/core/phones.py
"""
Module: Phone Numbers
Context: Core

One way to write a phone number down.

WhatsApp sends the sender as bare digits ("919444285541"). A number typed into
the app, or sent by a client that follows the E.164 convention, arrives with a
plus ("+919444285541"). Both are the same person, and comparing them as strings
split one customer into two conversation threads: the webhook wrote one, the
agent's reply went to the other, and neither showed the full history.

Every place that stores or looks up a number for a conversation runs it through
here first.
"""

import re
from typing import Optional

_DIGITS = re.compile(r"\D")


def normalise_phone(value: Optional[str]) -> Optional[str]:
    """
    Return the number in one canonical shape: '+' followed by digits.

    Handles the shapes that actually arrive: spaces, dashes and brackets,
    a leading "00" international prefix, and a missing plus. A value with no
    digits at all is returned unchanged rather than turned into "+", so a
    non-phone identifier is not silently mangled.
    """
    if value is None:
        return None

    digits = _DIGITS.sub("", value)
    if not digits:
        return value

    if digits.startswith("00"):
        digits = digits[2:]

    return f"+{digits}"
