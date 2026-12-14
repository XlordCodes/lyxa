# tests/unit/test_personalisation_parameters.py
"""
What a template parameter is allowed to carry.

A contact's name is typed by a person. Meta refuses a parameter with a new line,
a tab or a run of more than four spaces, and refuses one over 1024 characters,
so a name pasted out of an email used to make the send fail with the provider's
wording instead of going out.
"""

from app.models.crm import Contact
from app.services.personalisation import (
    MAX_PARAMETER_LENGTH,
    render,
    whatsapp_parameter,
)


def _contact(name: str) -> Contact:
    return Contact(name=name, email="a@example.com", phone="+919444285541")


def test_a_newline_and_a_tab_become_one_space():
    assert whatsapp_parameter("Asha\nMenon\tRao") == "Asha Menon Rao"


def test_a_long_run_of_spaces_collapses():
    assert whatsapp_parameter("Asha          Menon") == "Asha Menon"


def test_a_very_long_name_is_cut_with_an_ellipsis():
    value = whatsapp_parameter("A" * 2000)
    assert len(value) == MAX_PARAMETER_LENGTH
    assert value.endswith("\u2026")


def test_braces_are_left_alone_because_a_parameter_is_never_parsed():
    assert whatsapp_parameter("{{1}} Asha") == "{{1}} Asha"


def test_rendering_a_name_with_a_newline_produces_one_line():
    rendered = render(_contact("Asha\nMenon"), ["{name}"])
    assert rendered.ok
    assert rendered.values == ["Asha Menon"]


def test_a_fallback_with_a_newline_is_made_acceptable_too():
    rendered = render(_contact(""), ["{name|there\nfriend}"])
    assert rendered.ok
    assert rendered.values == ["there friend"]


def test_a_literal_with_a_tab_is_made_acceptable():
    rendered = render(_contact("Asha"), ["March\tstatement"])
    assert rendered.values == ["March statement"]
