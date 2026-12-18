"""
One number, one spelling.

A customer whose number was typed the way most people type it split into two
records, and an erasure then searched for a number the workspace did not hold
and reported success while the messages stayed. The fix starts here: every shape
a person types resolves to one canonical value, or is refused with a sentence
that says what to type instead.
"""
import pytest

from app.core.phones import PhoneRefused, canonical_phone, mobile_phone, normalise_phone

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
