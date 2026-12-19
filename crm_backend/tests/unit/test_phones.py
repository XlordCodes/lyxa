# tests/unit/test_phones.py
"""
One number, written the two ways this product needs it.

The workspace stores a number canonically, with a plus, so one customer's
messages stay in one thread. Meta wants the same number as bare digits. These
are the shapes that actually arrive from a form, a client and the webhook, and
what each of the two functions makes of them.
"""

import pytest

from app.core.phones import normalise_phone, wa_recipient


@pytest.mark.parametrize(
    "written, stored, sent",
    [
        ("+919000000001", "+919000000001", "919000000001"),
        ("919000000001", "+919000000001", "919000000001"),
        ("+91 90000 00001", "+919000000001", "919000000001"),
        ("+91 (900) 000-0001", "+919000000001", "919000000001"),
        # A client that writes the international prefix as 00.
        ("00919000000001", "+919000000001", "919000000001"),
    ],
)
def test_a_number_is_stored_with_a_plus_and_sent_without_one(written, stored, sent):
    assert normalise_phone(written) == stored
    assert wa_recipient(written) == sent


def test_a_value_with_no_digits_is_left_alone_rather_than_made_into_a_number():
    """
    A non-phone identifier is not silently turned into "+", and the provider's
    own refusal names the value it was given.
    """
    assert normalise_phone("not-a-number") == "not-a-number"
    assert wa_recipient("not-a-number") == "not-a-number"
    assert wa_recipient("") == ""
    assert wa_recipient(None) == ""
