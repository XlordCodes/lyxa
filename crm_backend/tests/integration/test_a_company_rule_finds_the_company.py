# tests/integration/test_a_company_rule_finds_the_company.py
"""
The class this covers: **a field the vocabulary offers that the resolver cannot read.**

``segments.FIELDS`` offers ``company``, and ``company`` is not a column: it is a
key inside ``Contact.custom_fields``, which is a JSON column. The resolver read it
with ``.astext``, which is a JSONB-only accessor. Validation accepted the rule and
the saved segment described itself correctly, so nothing complained until somebody
pressed preview - the whole path raised ``AttributeError`` on the way to a query.

``->>`` is the extraction the search index already uses for the same key, and it
is the one that gives back the text without the JSON quotes.
"""

import pytest

from app.models.crm import Contact
from app.services.segments import SegmentService


def _contact(db_session, tenant_id: int, owner_id: int, name: str, company: str = None):
    contact = Contact(
        tenant_id=tenant_id,
        name=name,
        owner_id=owner_id,
        custom_fields={"company": company} if company else {},
    )
    db_session.add(contact)
    db_session.commit()
    db_session.refresh(contact)
    return contact


def _resolve(db_session, tenant_id: int, rules: list):
    return SegmentService(db_session).resolve(
        tenant_id, {"match": "all", "rules": rules}, channel="email"
    )


def test_a_company_rule_matches_the_company_inside_the_custom_field(
    db_session, test_workspace, test_user
):
    tenant, _roles = test_workspace
    matching = _contact(db_session, tenant.id, test_user.id, "Asha", "Acme Textiles")
    _contact(db_session, tenant.id, test_user.id, "Ravi", "Zenith Foods")
    _contact(db_session, tenant.id, test_user.id, "Meera")

    resolution = _resolve(
        db_session, tenant.id, [{"field": "company", "op": "contains", "value": "Acme"}]
    )

    assert [contact.id for contact in resolution.matched] == [matching.id]


def test_a_company_rule_matches_the_whole_name_and_not_a_quoted_one(
    db_session, test_workspace, test_user
):
    """``->`` would have compared against '"Acme Textiles"' and matched nothing."""
    tenant, _roles = test_workspace
    matching = _contact(db_session, tenant.id, test_user.id, "Asha", "Acme Textiles")
    _contact(db_session, tenant.id, test_user.id, "Ravi", "Zenith Foods")

    resolution = _resolve(
        db_session,
        tenant.id,
        [{"field": "company", "op": "equals", "value": "acme textiles"}],
    )

    assert [contact.id for contact in resolution.matched] == [matching.id]


def test_a_company_rule_can_ask_for_the_contacts_with_no_company(
    db_session, test_workspace, test_user
):
    tenant, _roles = test_workspace
    _contact(db_session, tenant.id, test_user.id, "Asha", "Acme Textiles")
    blank = _contact(db_session, tenant.id, test_user.id, "Meera")

    resolution = _resolve(
        db_session, tenant.id, [{"field": "company", "op": "is_empty", "value": None}]
    )

    assert [contact.id for contact in resolution.matched] == [blank.id]
