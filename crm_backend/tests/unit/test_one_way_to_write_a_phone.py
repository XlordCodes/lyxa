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
# Two bugs in a row came from a fixed order of stripping: a plus skipped the
# trunk zero, then the trunk zero ran before the country code was known. Each
# fix moved the hole one spelling along, so these are properties over a
# generated corpus, and the corpus contains the spellings that broke.


def _spellings(national: str, country: str = "91") -> list[str]:
    """Every way one number is written, including every way that broke."""
    return [
        national,
        f"0{national}",
        f"0{national[:5]} {national[5:]}",
        f"{country}{national}",
        f"{country}0{national}",
        f"{country} {national}",
        f"+{country}{national}",
        f"+{country} {national[:5]} {national[5:]}",
        f"+0{country}{national}",
        f"0{country}{national}",
        f"00{country}{national}",
        f"00 {country} {national}",
        f"+0{national}",
        f"{country}-{national}",
        f"({national[:5]}) {national[5:]}",
        f"Mob: +{country} {national[:5]} {national[5:]}",
        f"{national[:5]} {national[5:]} (work)",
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

    A value the door writes has to be a value the door accepts unchanged, or the
    second pass through it invents a different number.
    """
    for national, typed in _corpus():
        once = canonical_phone(typed)
        assert canonical_phone(once) == once, f"{typed!r} -> {once!r} -> {canonical_phone(once)!r}"
        assert once == f"+91{national}", f"{typed!r} resolved to {once!r}"


def test_every_spelling_of_one_number_resolves_to_exactly_one_value():
    """
    One number, one canonical value - for every spelling in the corpus.

    Grouped by the number, so a spelling that resolves to a *different* value
    fails here and names itself rather than needing to be found by hand.
    """
    seen: dict[str, set[str]] = {}
    for national, typed in _corpus():
        seen.setdefault(national, set()).add(canonical_phone(typed))
    wrong = {number: values for number, values in seen.items() if values != {f"+91{number}"}}
    assert not wrong, f"spellings disagree: {list(wrong.items())[:3]}"


def test_the_family_is_the_same_number_every_time():
    """
    phone_forms() contains the canonical value and only values that resolve back
    to it.

    It is generated from the canonical value and filtered by the canonicaliser,
    so it cannot drift from what the door writes - the hand-written version left
    out "+09822222222", which is exactly what the door produced for a plus and a
    trunk zero.
    """
    for national, typed in _corpus():
        canonical = canonical_phone(typed)
        forms = phone_forms(typed)
        assert canonical in forms, f"{typed!r}: {canonical!r} missing from {forms}"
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
        ("9109822222222", "+919822222222"),
        ("91 09822222222", "+919822222222"),
        ("+0091 98222 22222", "+919822222222"),
        ("09822222222", "+919822222222"),
        ("0919811111111", "+919811111111"),
        ("0091 98222 22222", "+919822222222"),
    ],
)
def test_the_three_bugs_stay_fixed(typed, expected):
    """The spellings that each produced a wrong number: plus-then-trunk-zero,
    the trunk zero behind the country code, and the 00 prefix."""
    assert canonical_phone(typed) == expected


@pytest.mark.parametrize(
    "typed",
    [
        "+0 1234",                       # too short to be a number
        "9123456789 / 9123456780",       # two numbers in one field
        "+91 91234 56789, +91 91234 56780",
        "9123456789 and 9123456780",
        "++919811111111",                # two pluses
        "9811111111 ext 4",              # an extension, said rather than dropped
        "98111O11111",                   # a letter in the middle
        "123456",
        "+919811111111111111",
        "+91 98222 2222",                # nine digits: nobody has this number
        "+9198222222222",                # eleven digits
    ],
)
def test_what_is_not_exactly_one_number_is_refused(typed):
    with pytest.raises(PhoneRefused) as refused:
        canonical_phone(typed)
    assert str(refused.value).strip()


# --- The national shape -----------------------------------------------------
#
# A workspace is in a country. A bare number that does not validate in that
# country is refused, not naturalised: turning "4155552671" into +914155552671
# put a second contact beside the same person's +14155552671.


@pytest.mark.parametrize("typed", ["1234567890", "4155552671", "4412345678", "123456"])
def test_a_bare_number_that_is_not_an_indian_mobile_is_refused(typed):
    with pytest.raises(PhoneRefused) as refused:
        canonical_phone(typed)
    assert "country code" in str(refused.value)


@pytest.mark.parametrize(
    "typed,expected",
    [
        ("9822222222", "+919822222222"),          # mobile, no country code needed
        ("+914412345678", "+914412345678"),        # a landline written as one
        ("04412345678", "+914412345678"),          # the trunk zero in front of the STD code
    ],
)
def test_a_mobile_or_a_landline_written_as_one_is_accepted(typed, expected):
    assert canonical_phone(typed) == expected


@pytest.mark.parametrize("typed", ["+0900000001", "0900000001"])
def test_the_plus_does_not_change_the_answer_for_the_same_digits(typed):
    """Nine digits is not an Indian number either way, and not a foreign one by default."""
    with pytest.raises(PhoneRefused):
        canonical_phone(typed)


@pytest.mark.parametrize(
    "typed", ["Call: +91 98222 22222", "Ph: 98222 22222", "Tel: 98222 22222"]
)
def test_one_label_list_so_every_label_behaves_the_same(typed):
    assert canonical_phone(typed) == "+919822222222"


def test_an_extension_with_no_digits_is_still_an_extension():
    with pytest.raises(PhoneRefused) as refused:
        canonical_phone("9190000001 ext")
    assert "extension" in str(refused.value)
