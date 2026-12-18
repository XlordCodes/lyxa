"""
One number, one spelling.

A customer whose number was typed the way most people type it split into two
records, and an erasure then searched for a number the workspace did not hold
and reported success while the messages stayed. The fix starts here: every shape
a person types resolves to one canonical value, or is refused with a sentence
that says what to type instead.
"""
import pytest

import random

from app.core.phones import (
    PhoneRefused,
    canonical_phone,
    mobile_phone,
    normalise_phone,
    phone_forms,
)

#: Every shape the auditor typed, and the one number each of them is.
SAME_NUMBER = [
    "9811111111",
    "09811111111",
    "+91 98111 11111",
    "91-9811111111",
    "+919811111111",
    "+91 98111-11111",
    "0091 9811111111",
    "0919811111111",
]


@pytest.mark.parametrize("typed", SAME_NUMBER)
def test_every_shape_of_one_number_resolves_to_the_same_value(typed):
    assert canonical_phone(typed) == "+919811111111"


@pytest.mark.parametrize(
    "typed",
    ["9600000001", "+919600000001", "919600000001", "09600000001", "096000 00001"],
)
def test_one_leading_zero_does_not_make_a_second_person(typed):
    """The inbound case: four spellings, one conversation."""
    assert canonical_phone(typed) == "+919600000001"


@pytest.mark.parametrize("typed", ["04412345678", "044 1234 5678", "+914412345678"])
def test_a_landline_is_recorded_but_cannot_be_messaged(typed):
    """
    A customer with a landline is still a customer.

    The contact door keeps the number - a workspace that cannot write down a
    landline cannot record that person at all - and the send door refuses it,
    because Meta will not deliver to one and the customer would hear nothing.
    """
    assert canonical_phone(typed) == "+914412345678"
    with pytest.raises(PhoneRefused) as refused:
        mobile_phone(typed)
    assert "landline" in str(refused.value)
    assert "country code" in str(refused.value)


@pytest.mark.parametrize("typed", ["", "   ", "not a number", "abc"])
def test_something_that_is_not_a_number_is_refused(typed):
    with pytest.raises(PhoneRefused):
        canonical_phone(typed)


def test_matching_never_raises_and_never_invents_a_match():
    """A number that cannot resolve matches nothing, which is the right answer."""
    assert normalise_phone(None) is None
    assert normalise_phone("9811111111") == "+919811111111"
    # Not a phone number: the caller matching on it finds nothing, and the door
    # is where a person is told to type something else.
    assert normalise_phone("abc") == "abc"


# --- The invariants ---------------------------------------------------------
#
# The auditor found the hole by typing "+09822222222": a plus was read as "this
# already has a country code", so the trunk zero stayed, and the value the door
# wrote was not in the family the match looked for. Fixing that one string would
# leave the next spelling to be found the same way, so these are properties over
# a generated corpus rather than a list of cases.


def _spellings(national: str, country: str = "91") -> list[str]:
    """Every way one number is written, including the ones that broke."""
    return [
        national,
        f"0{national}",
        f"{country}{national}",
        f"+{country}{national}",
        f"+0{country}{national}",
        f"00{country}{national}",
        f"+{country} {national[:5]} {national[5:]}",
        f"{country}-{national}",
        f"+0 {national[:5]} {national[5:]}",
        f"({national[:5]}) {national[5:]}",
    ]


def _corpus(count: int = 200):
    """A deterministic corpus: every shape of a few hundred numbers."""
    rng = random.Random(20261218)
    for _ in range(count):
        # Indian mobiles start 6-9 and are ten digits.
        national = f"{rng.choice('6789')}{rng.randrange(10**9):09d}"
        for typed in _spellings(national):
            yield national, typed


def test_canonicalising_twice_changes_nothing():
    """
    Idempotence, over every shape of a few hundred numbers.

    This is the property the "+0" bug broke in spirit: a value the door writes
    has to be a value the door accepts unchanged, or the second pass through it
    invents a different number.
    """
    for national, typed in _corpus():
        once = canonical_phone(typed)
        assert canonical_phone(once) == once, f"{typed!r} -> {once!r} -> {canonical_phone(once)!r}"
        assert once == f"+91{national}", f"{typed!r} resolved to {once!r}"


def test_every_spelling_in_the_family_is_the_same_number():
    """
    phone_forms() contains the canonical value and only values that resolve back
    to it.

    The last version built the family by hand and left out "+09822222222", which
    is exactly what canonical_phone produced for a number typed with a plus and
    a trunk zero - so the duplicate check could not see the row the door had
    just written.
    """
    for national, typed in _corpus():
        canonical = canonical_phone(typed)
        forms = phone_forms(typed)
        assert canonical in forms, f"{typed!r}: {canonical!r} missing from {forms}"
        assert canonical_phone(typed) in forms
        for form in forms:
            assert canonical_phone(form) == canonical, (
                f"{typed!r}: {form!r} is in the family but resolves to "
                f"{canonical_phone(form)!r}, not {canonical!r}"
            )


@pytest.mark.parametrize(
    "typed,expected",
    [
        ("+09822222222", "+919822222222"),
        ("+0 98222 22222", "+919822222222"),
        ("+0091 98222 22222", "+919822222222"),
        ("09822222222", "+919822222222"),
        ("+91 98222 22222", "+919822222222"),
    ],
)
def test_a_plus_does_not_skip_the_trunk_zero(typed, expected):
    """The auditor's case: a plus followed by a trunk zero is not a country code."""
    assert canonical_phone(typed) == expected
    assert typed in phone_forms(expected) or canonical_phone(typed) in phone_forms(expected)


@pytest.mark.parametrize(
    "typed",
    [
        "+0 1234",                       # a plus, a trunk zero and four digits
        "9123456789 / 9123456780",       # two numbers pasted into one field
        "+91 91234 56789, +91 91234 56780",
        "9123456789 and 9123456780",
        "++919811111111",                # two pluses
        "9811111111 ext 4",              # not a number
        "98111O11111",                   # a letter in the middle
        "123456",                        # too short
        "+919811111111111111",           # too long
    ],
)
def test_what_is_not_one_phone_number_is_refused(typed):
    with pytest.raises(PhoneRefused) as refused:
        canonical_phone(typed)
    assert str(refused.value).strip()
