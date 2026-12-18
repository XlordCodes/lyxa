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


#: The country a bare national number belongs to. India today; a workspace
#: setting when there is one, which is why every caller passes it through.
DEFAULT_COUNTRY_CODE = "91"

#: Indian mobiles start 6-9. A number that does not is not a mobile, and
#: WhatsApp cannot message a landline.
_MOBILE_FIRST_DIGITS = "6789"


class PhoneRefused(ValueError):
    """A number that cannot be resolved to one canonical mobile number."""


def canonical_phone(value: Optional[str], country_code: str = DEFAULT_COUNTRY_CODE) -> str:
    """
    One canonical shape, computed once and stored: "+<country><national>".

    The shapes that arrive are the shapes people type: a bare ten-digit mobile,
    the same with a leading zero, a country code with or without a plus, spaces,
    dashes, brackets, and a "00" international prefix. All of them are the same
    person, and treating them as different strings split one customer into two
    histories - one of which is the only one an erasure finds.

    Raises PhoneRefused with a sentence that says what to type instead, rather
    than storing something a later match cannot find.
    """
    if value is None:
        raise PhoneRefused("A phone number is needed.")

    raw = str(value).strip()
    digits = _DIGITS.sub("", raw)
    if not digits:
        raise PhoneRefused("That does not contain a phone number.")

    had_plus = raw.startswith("+")
    if digits.startswith("00"):
        # The international prefix: 00 91 ... is +91 ...
        digits = digits[2:]
        had_plus = True

    if had_plus:
        national = digits
        # A plus with the country code attached, or a plus with a national
        # number and no country: resolve both to one shape.
        if national.startswith(country_code) and len(national) > 10:
            national = national[len(country_code):]
            if len(national) == 10 and national[0] not in _MOBILE_FIRST_DIGITS:
                raise PhoneRefused(
                    "That looks like a landline. A mobile number is needed, because "
                    "WhatsApp messages go to a phone - type it with the country code, "
                    f"for example +{country_code} and the ten digits."
                )
            return f"+{country_code}{national}"
        if len(national) == 10:
            if national[0] not in _MOBILE_FIRST_DIGITS:
                raise PhoneRefused(
                    "That looks like a landline. A mobile number is needed, because "
                    "WhatsApp messages go to a phone - type it with the country code, "
                    f"for example +{country_code} and the ten digits."
                )
            return f"+{country_code}{national}"
        return f"+{national}"

    # No plus: a leading zero is a national trunk prefix, not a digit of the
    # number. "09600000001" and "9600000001" are the same person.
    while digits.startswith("0"):
        digits = digits[1:]

    if len(digits) == 10:
        if digits[0] not in _MOBILE_FIRST_DIGITS:
            raise PhoneRefused(
                "That looks like a landline. A mobile number is needed, because "
                "WhatsApp messages go to a phone - type it with the country code, "
                f"for example +{country_code} and the ten digits."
            )
        return f"+{country_code}{digits}"

    if digits.startswith(country_code) and len(digits) > 10:
        return f"+{digits}"

    raise PhoneRefused(
        "That is not a phone number this workspace can message. Type it with the "
        f"country code, for example +{country_code} and the ten digits."
    )


def normalise_phone(value: Optional[str]) -> Optional[str]:
    """
    The canonical form, for callers that cannot refuse - matching, mostly.

    A value this cannot resolve comes back with its digits and a plus, which is
    what the old version returned for everything: a match against it finds
    nothing, and finding nothing is the correct answer for a number that is not
    a phone number. The door - creating a contact, sending a message - uses
    canonical_phone and refuses instead.
    """
    if value is None:
        return None
    try:
        return canonical_phone(value)
    except PhoneRefused:
        digits = _DIGITS.sub("", str(value))
        return f"+{digits}" if digits else value


def phone_forms(value: Optional[str]) -> set[str]:
    """
    Every spelling one number may be stored under, for a SQL ``in_()``.

    Equality on a single spelling is what split one customer in two: rows
    written before the door canonicalised hold whatever was typed, so a query
    that asks for one shape finds nothing and reports success. A query that asks
    for every shape finds the person either way.

    A value that is not a number contributes only itself, so a search never
    widens onto somebody else's row.
    """
    if value is None:
        return set()
    raw = str(value).strip()
    forms: set[str] = {raw} if raw else set()
    digits = _DIGITS.sub("", raw)
    if digits:
        forms.add(digits)
        if digits.startswith("00"):
            forms.add(digits[2:])
        # A trunk zero in front of a national number: "09600000001" and
        # "9600000001" are one person, and both spellings are in play.
        stripped = digits.lstrip("0")
        if stripped:
            forms.add(stripped)
    canonical = normalise_phone(raw)
    if canonical:
        # The family of spellings one mobile number is written in: with the
        # plus, as bare international digits, with the international prefix,
        # as a national number, and as a national number with its trunk zero.
        forms.add(canonical)
        international = canonical.lstrip("+")
        forms.add(international)
        forms.add("00" + international)
        national = (
            international[len(DEFAULT_COUNTRY_CODE):]
            if international.startswith(DEFAULT_COUNTRY_CODE) and len(international) > len(DEFAULT_COUNTRY_CODE)
            else international
        )
        forms.add(national)
        forms.add("0" + national)
    return forms


def wa_recipient(value: Optional[str]) -> str:
    """
    The shape Meta wants in a WhatsApp payload's "to": digits, no plus.

    The workspace stores numbers canonically ("+919444285541"), which is right
    for display and for comparing one customer's messages, and wrong for the
    Cloud API: Meta answers 400 for a "to" that carries a plus. Every outbound
    payload runs its recipient through here, so there is one answer to what
    shape a recipient takes.

    A value with no digits is returned as it came, so the provider's own refusal
    names the bad value instead of this function inventing an empty one.
    """
    digits = _DIGITS.sub("", value or "")
    if digits.startswith("00"):
        digits = digits[2:]
    return digits or (value or "")
