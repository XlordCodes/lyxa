# A sending domain is a hostname, not a string that contains one
#
# The class: a check that accepts something which merely contains the thing it is
# looking for. platform_domain_problem counted labels, so it refused an apex and
# accepted everything else - including "https://send.example.com", which has three
# labels and is not a hostname. Whatever passes here is placed between the "@" and
# the end of a From address, so a value that only contains a domain produces a
# header no mail server will parse, on every message sent on the platform key.
#
# So the value is parsed as a hostname: no scheme, no port, no path, no trailing
# dot, no whitespace, labels of letters, digits and hyphens. These tests are the
# rule, and the first five failed before the fix.

import pytest

from app.services.sender_identity import platform_domain_problem


@pytest.mark.parametrize(
    "value",
    [
        "https://send.example.com",
        "send.example.com/verify",
        "send.example.com:587",
        "send.example.com.",
        " send.example.com",
        "send.example.com ",
        "send example.com",
        "smtp://send.example.com",
        "",
    ],
)
def test_a_value_that_is_not_a_bare_hostname_is_refused(value):
    problem = platform_domain_problem(value)

    assert problem is not None
    assert "PLATFORM_SENDING_DOMAIN" in problem


@pytest.mark.parametrize(
    "value",
    [
        "send.example.com",
        "mail.eu.example.co.uk",
        "send.example-crm.io",
        "a.b.c",
    ],
)
def test_a_hostname_is_accepted(value):
    assert platform_domain_problem(value) is None


def test_an_apex_is_still_refused_for_its_own_reason():
    """The original rule stays: the platform never sends from an apex."""
    problem = platform_domain_problem("example.com")

    assert problem is not None
    assert "not a subdomain" in problem
