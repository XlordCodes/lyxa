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
#: An extension, in the shapes people type after a number.
_EXTENSION = re.compile(
    r"\b(?:ext\.?|extension|x)\s*\d{0,6}\b|#\s*\d{0,6}\b", re.IGNORECASE
)
#: A label in front of the number: "Mob:", "Work:", "Mobile:", "Phone:".
_LABEL_WORDS = (
    "tel|telephone|phone|ph|mobile|mob|cell|call|work|home|office|whatsapp|fax|landline"
)
_LABEL = re.compile(rf"^\s*(?:{_LABEL_WORDS})\s*[:\-]\s*", re.IGNORECASE)
#: The same label after it, in brackets: "98222 22222 (work)".
_TRAILING_LABEL = re.compile(
    rf"\s*[\[(]\s*(?:{_LABEL_WORDS})\s*[\])]\s*$", re.IGNORECASE
)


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

    This parses rather than strips. The two bugs before it were both a fixed
    order of stripping: a plus skipped the trunk zero, and then the trunk zero
    ran before the country code was known, so "91 09822222222" kept its zero
    behind the country code and became a number nobody has. Each fix moved the
    bug one spelling along.

    So: read the value as a small set of possible interpretations, resolve each
    one, and accept only when exactly one of them is a valid number.

    - "international": a leading plus, or a leading "00", means the digits
      begin with a country code.
    - "workspace": no plus. Trunk zeros come off, then the workspace's country
      code if it is there, then trunk zeros again - and what is left must be a
      national number.

    The national part is exactly ten digits, which is what an Indian number is.
    A nine-digit or eleven-digit "+91..." is refused rather than stored: it is
    not a number anybody has, and nothing later would ever surface it.

    Raises PhoneRefused with a sentence that says what to type instead.
    """
    if value is None:
        raise PhoneRefused("A phone number is needed.")

    raw = str(value).strip()
    if not raw:
        raise PhoneRefused("That does not contain a phone number.")

    raw = _strip_label(raw)

    extension = _EXTENSION.search(raw)
    if extension:
        # Not dropped and not guessed at. An extension is a switchboard, and a
        # CRM's phone field holds the number a message can reach.
        raise PhoneRefused(
            f"That number carries an extension ({extension.group(0).strip()}). A CRM "
            "stores the number itself, not the extension - type the number without it."
        )

    if _TWO_NUMBERS.search(raw):
        if len(_LONG_DIGIT_RUNS.findall(raw)) > 1:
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
    if not digits:
        raise PhoneRefused("That does not contain a phone number.")

    # The interpretations this value could have, in a fixed order. Each one
    # offers the readings that are conceivable for it; exactly one value may
    # come out, because two would mean the value is ambiguous and guessing at an
    # ambiguous number is how one customer becomes two.
    candidates: list[tuple[str, str]] = []
    if had_plus:
        candidates.append(("international", digits))
    else:
        if digits.startswith("00"):
            candidates.append(("international", digits[2:]))
        candidates.append(("workspace", digits))

    resolved: set[str] = set()
    for kind, candidate in candidates:
        resolved |= _readings(kind, candidate, country_code)

    if not resolved:
        raise PhoneRefused(
            "That is not a phone number this workspace can store. Type it as the "
            f"country code and the ten digits, for example +{country_code} and the number."
        )
    if len(resolved) > 1:
        raise PhoneRefused(
            "That could be read as more than one number. Type it with the country "
            f"code, for example +{country_code} and the ten digits."
        )
    return resolved.pop()


def _readings(kind: str, digits: str, country_code: str) -> set[str]:
    """
    Every number this reading of the digits could be.

    Both readings are offered whenever both are conceivable, because which one is
    right is decided by which one is a valid number - not by the order they are
    tried. A national number that happens to begin with the country code
    ("9197012952") is the case that made this necessary: reading the leading 91
    as a country code leaves eight digits, and only the other reading is a number
    at all.
    """
    had_trunk_zero = digits.startswith("0")
    stripped = digits.lstrip("0")
    found: set[str] = set()

    if stripped.startswith(country_code):
        national = stripped[len(country_code):].lstrip("0")
        if _is_indian_national(national, written_as_landline=True):
            found.add(f"+{country_code}{national}")
    elif kind == "international":
        # Another country's number, kept as it was written - but not when the
        # digits are a length an Indian number has, because then the plus has
        # changed the answer for a number the same digits give without it.
        if len(stripped) not in (9, 10) and 7 <= len(stripped) <= 15:
            found.add(f"+{stripped}")

    if len(stripped) == 10 and _is_indian_national(
        stripped, written_as_landline=had_trunk_zero
    ):
        found.add(f"+{country_code}{stripped}")

    return found


def _is_indian_national(national: str, written_as_landline: bool) -> bool:
    """
    Whether these ten digits are an Indian number, and which kind.

    A mobile is ten digits starting 6-9: that is every Indian mobile, and no
    landline. A landline is a ten-digit number starting 1-5, but only when it was
    written as one - with the country code, or with the trunk zero in front of
    the STD code. A bare ten-digit number starting 1-5 is as likely to be another
    country's number typed without its code ("4155552671"), and turning that into
    an Indian number is the coercion this exists to stop.
    """
    if len(national) != 10:
        return False
    if national[0] in _MOBILE_FIRST_DIGITS:
        return True
    return written_as_landline


def _strip_label(value: str) -> str:
    """
    A word that says what kind of number this is, taken off the front or back.

    "Mob: +91 98222 22222" is one number with a label, not two values: the label
    says which line it is, and dropping it loses nothing. A label that names a
    different number ("Mob: ... / Work: ...") still trips the two-numbers check,
    because both numbers are still in the value.
    """
    return _TRAILING_LABEL.sub("", _LABEL.sub("", value)).strip()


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
