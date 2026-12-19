# tests/unit/test_a_landline_is_not_offered_a_send.py
"""
A number WhatsApp cannot reach is not offered as somewhere to send.

A contact keeps the number the customer gave, landline or not: a workspace that
cannot write down a landline cannot record that customer at all. What must not
happen is a send box that offers to message one and lets Meta be the one to say
no - the person on the other end never hears anything, and the screen said the
send was possible.

The rule is phones.mobile_phone, the same function the send door refuses with,
so the screen and the door cannot come to different conclusions about one number.
"""
from datetime import datetime, timezone

from app.schemas.crm import ContactOut, LeadOut, LeadStatus

NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


def _contact(phone):
    return ContactOut(id=1, name="Shop", phone=phone, created_at=NOW)


def _lead(phone):
    return LeadOut(
        id=1, name="Shop", phone=phone, status=LeadStatus.new, created_at=NOW, tenant_id=1
    )


def test_a_landline_contact_is_not_reachable():
    assert _contact("+914424441234").whatsapp_reachable is False


def test_a_mobile_contact_is_reachable():
    assert _contact("+919444285541").whatsapp_reachable is True


def test_a_contact_with_no_number_is_not_reachable():
    assert _contact(None).whatsapp_reachable is False


def test_a_landline_lead_is_not_reachable():
    assert _lead("+914424441234").whatsapp_reachable is False


def test_a_mobile_lead_is_reachable():
    assert _lead("+919444285541").whatsapp_reachable is True
