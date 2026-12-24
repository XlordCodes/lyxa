# app/services/personalisation.py
"""
Module: Personalisation
Context: Campaigns

Turning one campaign into one message per person.

A WhatsApp template's variables are positional: {{1}}, {{2}}. A campaign says
what each position means, once, as a token like ``{first_name}`` or
``{first_name|there}``. This module resolves those tokens against a contact.

Two rules decide the behaviour:

- **A fallback is explicit.** ``{first_name|there}`` says what to write when the
  field is empty. ``{first_name}`` says nothing about that, and the honest
  answer is not to invent one: a message that reads "Hi ," is worse than a
  message that did not go, and worse still is a message that says "Hi Customer"
  when nobody chose that word. So a token with no fallback and no value skips
  the recipient, with the reason recorded on the message.
- **A token is a field name, not an expression.** The vocabulary is the contact
  columns the product actually holds. Nothing is evaluated, so a contact cannot
  reach into another record through a value.
"""

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.core.phones import normalise_phone
from app.models.crm import Contact

#: {field} or {field|fallback}. No spaces, no nesting: the whole grammar.
TOKEN = re.compile(r"^\{([a-z_][a-z0-9_]*)(?:\|([^}]*))?\}$")

#: What a campaign may name. Each is a column the product holds, or a value
#: derived from one in a way a person can predict.
FIELDS = {
    "name": "the contact's full name",
    "first_name": "the first word of the name",
    "last_name": "everything after the first word",
    "email": "the email address",
    "phone": "the phone number",
    "company": "custom_fields.company",
}

MAX_TOKEN_LENGTH = 80

#: Meta refuses a template parameter that carries a new line, a tab, or more
#: than four spaces in a row, and refuses one longer than 1024 characters. A
#: contact's name is typed by a person and can hold any of those, so the value is
#: made acceptable before it is sent rather than letting the send fail with the
#: provider's wording. Braces are left alone on purpose: a parameter value is
#: never parsed as template syntax, so a name that looks like ``{{1}}`` is only
#: ever a strange name.
MAX_PARAMETER_LENGTH = 1024


def whatsapp_parameter(value: str) -> str:
    """
    One parameter value, in the shape the provider accepts.

    Whitespace of any kind becomes a single space, so a name pasted with a line
    break in it does not make the send fail. A value longer than the provider's
    limit is cut with an ellipsis rather than dropped, because the message still
    has to read as a sentence.
    """
    text = " ".join((value or "").split())
    if len(text) > MAX_PARAMETER_LENGTH:
        text = text[: MAX_PARAMETER_LENGTH - 1].rstrip() + "\u2026"
    return text


class PersonalisationError(ValueError):
    """A token the product cannot resolve."""


@dataclass
class Rendered:
    """One recipient's values, or why they cannot be produced."""

    values: List[str]
    missing: Optional[str] = None

    @property
    def ok(self) -> bool:
        """Whether every token found a value, so the message can be sent as rendered."""
        return self.missing is None


def validate_tokens(tokens: Any) -> List[str]:
    """Check the campaign's variable list before it is stored."""
    if tokens is None:
        return []
    if not isinstance(tokens, list):
        raise PersonalisationError("Personalisation is a list of values, one per template variable.")
    cleaned: List[str] = []
    for index, token in enumerate(tokens, start=1):
        if not isinstance(token, str):
            raise PersonalisationError(f"Variable {index} is not text.")
        if len(token) > MAX_TOKEN_LENGTH:
            raise PersonalisationError(f"Variable {index} is longer than {MAX_TOKEN_LENGTH} characters.")
        match = TOKEN.match(token.strip())
        if match and match.group(1) not in FIELDS:
            raise PersonalisationError(
                f"Variable {index} names '{match.group(1)}', which is not a field a campaign can use. "
                f"Use one of: {', '.join(FIELDS)}."
            )
        cleaned.append(token)
    return cleaned


def _value(contact: Contact, field: str) -> str:
    if field == "name":
        return (contact.name or "").strip()
    if field == "first_name":
        return (contact.name or "").strip().split(" ")[0] if (contact.name or "").strip() else ""
    if field == "last_name":
        parts = (contact.name or "").strip().split(" ")
        return " ".join(parts[1:]) if len(parts) > 1 else ""
    if field == "email":
        return (contact.email or "").strip()
    if field == "phone":
        # The canonical spelling, so a message reads the same number the inbox
        # shows for that customer rather than whatever was typed once.
        return normalise_phone(contact.phone) or ""
    if field == "company":
        custom = contact.custom_fields or {}
        if isinstance(custom, dict):
            return str(custom.get("company") or "").strip()
        return ""
    return ""


def render(contact: Contact, tokens: Sequence[str]) -> Rendered:
    """
    Resolve one recipient's values.

    A literal (anything that is not a token) is passed through unchanged, so a
    campaign can say "your March statement" without a field behind it.
    """
    values: List[str] = []
    for token in tokens:
        match = TOKEN.match(token.strip())
        if not match:
            values.append(whatsapp_parameter(token))
            continue

        field_name, fallback = match.group(1), match.group(2)
        value = _value(contact, field_name)
        if value:
            values.append(whatsapp_parameter(value))
        elif fallback is not None:
            values.append(whatsapp_parameter(fallback))
        else:
            # No value and no fallback: the message would go out with a gap in
            # it. Skip this person and say which field was missing.
            return Rendered(values=[], missing=field_name)
    return Rendered(values=values)


def fill_text(
    text: str, contact: Optional[Contact], tokens: Sequence[str]
) -> Tuple[str, Optional[str]]:
    """
    Put one recipient's values into a piece of text.

    The email path stores its body with the tokens still in it, so this is the
    step that turns "Hi {name|there}" into "Hi Asha". Returns the filled text,
    or the name of the field that had no value and no fallback - the caller
    skips that person rather than sending them a gap.
    """
    body = text or ""
    for token in tokens or []:
        cleaned = (token or "").strip()
        match = TOKEN.match(cleaned)
        if not match:
            continue

        field_name, fallback = match.group(1), match.group(2)
        value = _value(contact, field_name) if contact is not None else ""
        if not value:
            if fallback is None:
                return body, field_name
            value = fallback
        body = body.replace(cleaned, value)
    return body, None


def preview(contact: Contact, tokens: Sequence[str], template_text: Optional[str] = None) -> Dict[str, Any]:
    """What one recipient would receive, for the campaign builder's preview."""
    rendered = render(contact, tokens)
    body = template_text
    if body:
        for index, value in enumerate(rendered.values, start=1):
            body = body.replace(f"{{{{{index}}}}}", value)
    return {
        "contact_id": contact.id,
        "name": contact.name,
        "values": rendered.values,
        "missing": rendered.missing,
        "text": body,
    }
