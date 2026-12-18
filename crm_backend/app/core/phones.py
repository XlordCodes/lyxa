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

#: What separates one number from another when somebody pastes two into a field.
_TWO_NUMBERS = re.compile(r"[,/;&]|\band\b", re.IGNORECASE)
#: Runs of six or more digits: two of them are two numbers, not one.
_LONG_DIGIT_RUNS = re.compile(r"\d{6,}")
#: Everything a phone number may contain. Anything else is not a number.
_NOT_PHONE = re.compile(r"[^\d\s\-.()\[\]+]")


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
    the same with a leading zero, a country code with or without a plus, a plus
    with a trunk zero still on it ("+098..."), spaces, dashes, brackets, and a
    "00" international prefix. All of them are one person, and treating them as
    different strings split one customer into two histories - one of which is
    the only one an erasure finds.

    The order is fixed, because the last bug was an order: separators, then at
    most one leading plus, then trunk zeros, then the country code. A plus must
    not skip the trunk-zero step - "+09822222222" is a plus followed by a trunk
    zero, not a country code beginning with zero, and reading it the other way
    stored a number nothing could ever match.

    Raises PhoneRefused with a sentence that says what to type instead, rather
    than storing something a later match cannot find.
    """
    if value is None:
        raise PhoneRefused("A phone number is needed.")

    raw = str(value).strip()
    if not raw:
        raise PhoneRefused("That does not contain a phone number.")

    # Two numbers pasted into one field. Checked before anything is stripped,
    # because concatenating them produces a number that looks plausible and
    # belongs to nobody.
    if _TWO_NUMBERS.search(raw):
        groups = _LONG_DIGIT_RUNS.findall(raw)
        if len(groups) > 1:
            raise PhoneRefused(
                "That looks like two numbers. A contact has one phone number - "
                "save the second one on its own record."
            )
        raise PhoneRefused(
            "A phone number is digits, spaces, dashes, brackets and one leading plus."
        )

    if raw.count("+") > 1:
        raise PhoneRefused(
            "A phone number has one country-code plus at most - that has several."
        )
    if _NOT_PHONE.search(raw):
        raise PhoneRefused(
            "A phone number is digits, spaces, dashes, brackets and one leading plus."
        )

    had_plus = raw.startswith("+")
    digits = _DIGITS.sub("", raw)

    # The trunk zero, whether or not there is a plus in front of it. A leading
    # zero is never part of a national number; it is the prefix that says "this
    # is a local number", and it can sit after a plus as easily as before one.
    digits = digits.lstrip("0")
    # A "00" international prefix is two trunk zeros, already gone. Kept here as
    # a statement of the rule rather than a branch that can never be taken.

    if not digits:
        raise PhoneRefused("That does not contain a phone number.")

    if len(digits) < 7 or len(digits) > 15:
        raise PhoneRefused(
            f"That is {len(digits)} digits. A phone number has between 7 and 15, "
            f"including the country code - type it as +{country_code} and the ten digits."
        )

    if digits.startswith(country_code) and len(digits) > 10:
        return f"+{digits}"
    if len(digits) == 10:
        return f"+{country_code}{digits}"
    if had_plus:
        # Another country's number, kept as it was written: this workspace does
        # not message it, and guessing at its country would invent a number.
        return f"+{digits}"

    raise PhoneRefused(
        "That is not a phone number this workspace can message. Type it with the "
        f"country code, for example +{country_code} and the ten digits."
    )


def _resolves_to(value: str, canonical: str) -> bool:
    """Whether this spelling is the same number, without raising."""
    try:
        return canonical_phone(value) == canonical
    except PhoneRefused:
        return False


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


def mobile_phone(value: Optional[str], country_code: str = DEFAULT_COUNTRY_CODE) -> str:
    """
    The canonical number, and one a WhatsApp message can reach.

    A contact record holds the number the customer gave, landline or not: a
    workspace that cannot write down a landline cannot record that customer at
    all. What cannot happen is a message sent to one - Meta refuses it, and the
    person on the other end never hears anything - so the send door asks for
    this, and says why in a sentence.
    """
    canonical = canonical_phone(value, country_code)
    national = canonical.lstrip("+")
    if national.startswith(country_code):
        national = national[len(country_code):]
    if len(national) == 10 and national[0] not in _MOBILE_FIRST_DIGITS:
        raise PhoneRefused(
            "That looks like a landline. A mobile number is needed, because "
            "WhatsApp messages go to a phone - type it with the country code, "
            f"for example +{country_code} and the ten digits."
        )
    return canonical


def phone_forms(value: Optional[str]) -> set[str]:
    """
    Every spelling one number may be stored under, for a SQL ``in_()``.

    Equality on a single spelling is what split one customer in two: rows
    written before the door canonicalised hold whatever was typed, so a query
    that asks for one shape finds nothing and reports success. A query that asks
    for every shape finds the person either way.

    The family is generated from the canonical value and then filtered by the
    canonicaliser itself, so it cannot drift from what the door writes - the
    last version built it by hand and left out "+09822222222", which is exactly
    a value the door produced.

    A value that is not a number comes back as itself and its digits, so a
    search on it finds only what was actually stored under it.
    """
    if value is None:
        return set()

    raw = str(value).strip()
    if not raw:
        return set()

    try:
        canonical = canonical_phone(raw)
    except PhoneRefused:
        digits = _DIGITS.sub("", raw)
        forms = {raw}
        if digits:
            forms.add(digits)
            forms.add(f"+{digits}")
        return forms

    international = canonical.lstrip("+")
    national = (
        international[len(DEFAULT_COUNTRY_CODE):]
        if international.startswith(DEFAULT_COUNTRY_CODE)
        else international
    )

    candidates = {
        canonical,
        international,
        f"00{international}",
        national,
        f"0{national}",
        f"+{national}",
        f"+0{national}",
        raw,
    }
    # Every member has to canonicalise to the same number; anything that does
    # not is somebody else's number and has no place in this family.
    return {form for form in candidates if form and _resolves_to(form, canonical)}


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
