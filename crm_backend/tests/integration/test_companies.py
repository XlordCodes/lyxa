# tests/integration/test_companies.py
"""
Companies: one record per firm, and the people attached to it.

The rules worth a test rather than a comment:

- a firm is found by its domain, and a second record for the same domain is
  refused, because two "Acme" rows is the failure that makes the object useless;
- a personal address never creates or joins a company - gmail.com is not a
  customer;
- the backfill turns what was typed into a contact's `company` field into a row
  and links it, so nobody re-enters their own data;
- a contact can sit at two firms, and exactly one of them is first;
- one workspace cannot see or link another's companies.
"""

from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.core.domains import company_domain_for, domain_of
from app.models.company import Company, ContactCompany
from app.models.crm import Contact

pytestmark = pytest.mark.asyncio


def _contact(db: Session, me, name="Buyer", email=None, company=None):
    contact = Contact(
        tenant_id=me.tenant_id,
        name=name,
        email=email,
        owner_id=me.id,
        custom_fields={"company": company} if company else {},
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def test_a_company_is_one_record_per_domain(client, db_session, make_workspace_user, headers_for):
    me = make_workspace_user(role="member")

    first = await client.post(
        "/v1/api/companies",
        json={"name": "Chennai Print Works", "domain": "chennaiprintworks.in"},
        headers=headers_for(me),
    )
    assert first.status_code == 201, first.text
    assert first.json()["contact_count"] == 0

    # The same firm again, with the domain in a different case: refused, and the
    # refusal names the record that already exists.
    second = await client.post(
        "/v1/api/companies",
        json={"name": "Chennai Printworks", "domain": "ChennaiPrintWorks.in"},
        headers=headers_for(me),
    )
    assert second.status_code == 409, second.text
    assert "Chennai Print Works" in second.json()["detail"]


async def test_a_contact_is_attached_to_the_company_its_address_belongs_to(
    client, db_session, make_workspace_user, headers_for
):
    from app.services.company_service import CompanyService

    me = make_workspace_user(role="member")
    created = await client.post(
        "/v1/api/companies",
        json={"name": "Chennai Print Works", "domain": "chennaiprintworks.in"},
        headers=headers_for(me),
    )
    company_id = created.json()["id"]

    contact = _contact(db_session, me, name="Vikram", email="vikram@chennaiprintworks.in")
    linked = CompanyService(db_session).link_by_domain(me.tenant_id, contact)

    assert linked is not None and linked.id == company_id
    detail = await client.get(f"/v1/api/companies/{company_id}", headers=headers_for(me))
    assert [row["contact_id"] for row in detail.json()["contacts"]] == [contact.id]
    assert detail.json()["contacts"][0]["is_primary"] is True


async def test_a_personal_address_never_joins_a_company(
    client, db_session, make_workspace_user, headers_for
):
    from app.services.company_service import CompanyService

    me = make_workspace_user(role="member")
    await client.post(
        "/v1/api/companies",
        json={"name": "Gmail", "domain": "gmail.com"},
        headers=headers_for(me),
    )
    contact = _contact(db_session, me, name="Personal", email="someone@gmail.com")

    assert CompanyService(db_session).link_by_domain(me.tenant_id, contact) is None


async def test_the_backfill_turned_what_was_typed_into_records(db_session, make_workspace_user):
    """
    The migration's own work, asserted on rows it made.

    Existing workspaces carry the company as free text. The migration creates one
    record per distinct name and links the people whose text matches it, so a
    workspace that upgrades finds its companies already there.
    """
    from sqlalchemy import text

    from app.services.company_backfill import BACKFILL_SQL

    me = make_workspace_user(role="admin")
    a = _contact(db_session, me, name="A", company="  acme traders ")
    b = _contact(db_session, me, name="B", company="Acme Traders")

    # The same statements the migration runs, against a workspace that has the
    # typed text in it. Running them twice must not double anything.
    db_session.execute(text(BACKFILL_SQL))
    db_session.execute(text(BACKFILL_SQL))
    db_session.commit()

    companies = db_session.query(Company).filter(Company.tenant_id == me.tenant_id).all()
    acme = [c for c in companies if c.name.lower() == "acme traders"]
    assert len(acme) == 1, f"the same firm became {len(acme)} records"

    links = (
        db_session.query(ContactCompany)
        .filter(ContactCompany.company_id == acme[0].id)
        .all()
    )
    assert {link.contact_id for link in links} == {a.id, b.id}


async def test_a_contact_can_sit_at_two_firms_and_only_one_is_first(
    client, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user(role="member")
    one = (await client.post("/v1/api/companies", json={"name": "One"}, headers=headers_for(me))).json()
    two = (await client.post("/v1/api/companies", json={"name": "Two"}, headers=headers_for(me))).json()
    contact = _contact(db_session, me, name="Both", email="both@example.com")

    await client.post(
        f"/v1/api/companies/{one['id']}/contacts",
        json={"contact_id": contact.id, "is_primary": True, "title": "Owner"},
        headers=headers_for(me),
    )
    await client.post(
        f"/v1/api/companies/{two['id']}/contacts",
        json={"contact_id": contact.id, "is_primary": True},
        headers=headers_for(me),
    )

    links = (
        db_session.query(ContactCompany)
        .filter(ContactCompany.contact_id == contact.id)
        .all()
    )
    assert len(links) == 2
    assert sum(1 for link in links if link.is_primary) == 1, "two companies claim to be the first"


async def test_another_workspaces_company_is_not_found(
    client, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user(role="member", name="Owner")
    stranger = make_workspace_user(role="member", name="Stranger")
    created = await client.post(
        "/v1/api/companies", json={"name": "Private Ltd"}, headers=headers_for(owner)
    )
    company_id = created.json()["id"]

    res = await client.get(f"/v1/api/companies/{company_id}", headers=headers_for(stranger))
    assert res.status_code == 404, res.text


def test_domains_normalise_to_the_registrable_name():
    """The pure rule the linking rests on."""
    assert domain_of("buyer@info.chennaiprintworks.co.in") == "chennaiprintworks.co.in"
    assert domain_of("buyer@ChennaiPrintWorks.IN") == "chennaiprintworks.in"
    assert company_domain_for("someone@gmail.com") is None
    assert company_domain_for("someone@yahoo.co.in") is None
    assert company_domain_for("not-an-email") is None


async def test_the_contact_side_lists_the_firms_that_person_is_at(
    client, db_session, make_workspace_user, headers_for
):
    """The drawer asks from the contact, so the answer has to be on the contact."""
    me = make_workspace_user(role="member")
    one = (await client.post("/v1/api/companies", json={"name": "One"}, headers=headers_for(me))).json()
    two = (await client.post("/v1/api/companies", json={"name": "Two"}, headers=headers_for(me))).json()
    contact = _contact(db_session, me, name="Both", email="both@example.com")
    other = _contact(db_session, me, name="Elsewhere", email="else@example.com")

    await client.post(
        f"/v1/api/companies/{one['id']}/contacts",
        json={"contact_id": contact.id, "is_primary": False},
        headers=headers_for(me),
    )
    await client.post(
        f"/v1/api/companies/{two['id']}/contacts",
        json={"contact_id": contact.id, "is_primary": True},
        headers=headers_for(me),
    )

    res = await client.get(f"/v1/api/contacts/{contact.id}/companies", headers=headers_for(me))
    assert res.status_code == 200, res.text
    # The first one first, and only this person's firms.
    assert [row["name"] for row in res.json()] == ["Two", "One"]

    stranger = await client.get(f"/v1/api/contacts/{other.id}/companies", headers=headers_for(me))
    assert stranger.json() == []
