# tests/unit/test_totp.py
"""
The TOTP implementation, against the RFC's own numbers.

RFC 6238 publishes test vectors for an 8-digit SHA-1 code. This product shows
six digits, so the check is the last six of each vector's published value: if
the HMAC, the truncation or the counter were wrong, the digits would not line up.
"""

from datetime import datetime, timezone

import pytest

from app.services import mfa

#: RFC 6238 appendix B, SHA-1 rows. The secret is "12345678901234567890" in ASCII.
RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
RFC_VECTORS = [
    (59, "94287082"),
    (1111111109, "07081804"),
    (1111111111, "14050471"),
    (1234567890, "89005924"),
    (2000000000, "69279037"),
    (20000000000, "65353130"),
]


@pytest.mark.parametrize("epoch, expected", RFC_VECTORS)
def test_the_rfc_vectors_match(epoch: int, expected: str):
    counter = epoch // mfa.PERIOD
    assert mfa.code_at(RFC_SECRET, counter) == expected[-mfa.DIGITS :]


def test_a_code_is_accepted_for_its_own_moment():
    secret = mfa.generate_secret()
    now = datetime.now(timezone.utc)
    code = mfa.code_at(secret, mfa.current_counter(now))

    assert mfa.matching_step(secret, code, now) is not None


def test_a_code_from_a_minute_ago_is_still_accepted():
    secret = mfa.generate_secret()
    now = datetime.now(timezone.utc)
    earlier = mfa.code_at(secret, mfa.current_counter(now) - 1)

    assert mfa.matching_step(secret, earlier, now) is not None


def test_a_code_from_ten_minutes_ago_is_refused():
    secret = mfa.generate_secret()
    now = datetime.now(timezone.utc)
    stale = mfa.code_at(secret, mfa.current_counter(now) - 20)

    assert mfa.matching_step(secret, stale, now) is None


def test_the_wrong_code_is_refused():
    secret = mfa.generate_secret()
    now = datetime.now(timezone.utc)
    right = mfa.code_at(secret, mfa.current_counter(now))
    wrong = f"{(int(right) + 1) % 1000000:06d}"

    assert mfa.matching_step(secret, wrong, now) is None


def test_something_that_is_not_a_code_is_refused():
    secret = mfa.generate_secret()
    for junk in ("", "abcdef", "12345", "1234567", "12 34 56"):
        assert mfa.matching_step(secret, junk) is None


def test_the_provisioning_uri_names_the_issuer_and_carries_the_secret():
    secret = mfa.generate_secret()
    uri = mfa.provisioning_uri(secret, "asha@buyer.example")

    assert uri.startswith("otpauth://totp/")
    assert f"secret={secret}" in uri
    assert "issuer=Northstar" in uri
    assert "asha%40buyer.example" in uri


def test_the_secret_is_not_stored_in_clear():
    class Row:
        mfa_secret_encrypted = None

    row = Row()
    secret = mfa.generate_secret()
    mfa.store_secret(row, secret)

    assert row.mfa_secret_encrypted
    assert secret not in row.mfa_secret_encrypted
    assert mfa.secret_for(row) == secret
