# tests/integration/test_imports.py
"""
Importing a spreadsheet: the preview tells the truth, and the commit does
exactly what the preview said.

The two failure modes this is written against are the ones that cost somebody a
morning: a file imported twice doubling the list, and a row quietly not landing
with a cheerful "imported 40 rows" over the top of it.
"""

import pytest
from httpx import AsyncClient

from app.models.company import Company, ContactCompany
from app.models.crm import Contact

pytestmark = pytest.mark.asyncio


def _rows(*rows):
    return [dict(row) for row in rows]


async def test_the_preview_writes_nothing_and_says_what_would_happen(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    db_session.add(Contact(tenant_id=me.tenant_id, name="Already Here", email="here@buyer.example", owner_id=me.id))
    db_session.commit()

    payload = {
        "entity": "contacts",
        "rows": _rows(
            {"Name": "Asha Rao", "Email": "asha@buyer.example", "Phone": "+919400020001"},
            {"Name": "Already Here", "Email": "here@buyer.example"},
            {"Email": "nobody@buyer.example"},
        ),
    }
    res = await client.post("/v1/api/imports/preview", json=payload, headers=headers_for(me))
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["would_create"] == 1
    assert body["duplicates"] == 1
    assert body["invalid"] == 1
    assert [row["action"] for row in body["rows"]] == ["create", "duplicate", "invalid"]
    assert body["rows"][1]["matched_id"] is not None
    assert "no name" in body["rows"][2]["reason"]

    db_session.expire_all()
    assert db_session.query(Contact).filter(Contact.tenant_id == me.tenant_id).count() == 1, "a preview wrote a row"


async def test_committing_the_same_file_twice_does_not_double_the_list(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    payload = {
        "entity": "contacts",
        "rows": _rows(
            {"Name": "Asha Rao", "Email": "asha@buyer.example"},
            {"Name": "Vikram Shah", "Phone": "+919400020002"},
        ),
    }

    first = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))
    assert first.status_code == 200, first.text
    assert first.json()["created"] == 2

    second = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))
    assert second.json()["created"] == 0
    assert second.json()["duplicates_skipped"] == 2
    assert all(row["action"] == "duplicate" for row in second.json()["rows"])

    db_session.expire_all()
    assert db_session.query(Contact).filter(Contact.tenant_id == me.tenant_id).count() == 2


async def test_a_duplicate_inside_one_file_names_the_row_it_matches(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    payload = {
        "entity": "contacts",
        "rows": _rows(
            {"Name": "Asha Rao", "Email": "asha@buyer.example"},
            {"Name": "Asha R", "Email": "ASHA@buyer.example"},
        ),
    }

    res = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))
    body = res.json()

    assert body["created"] == 1
    assert body["rows"][1]["action"] == "duplicate"
    assert body["rows"][1]["matched_row"] == 1
    assert "row 1" in body["rows"][1]["reason"]


async def test_a_phone_written_five_ways_is_one_customer(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    payload = {
        "entity": "contacts",
        "rows": _rows(
            {"Name": "Asha", "Phone": "+91 94000 20001"},
            {"Name": "Asha again", "Phone": "919400020001"},
            {"Name": "Asha third", "Phone": "(+91) 94000-20001"},
        ),
    }

    res = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))

    assert res.json()["created"] == 1
    assert res.json()["duplicates_skipped"] == 2


async def test_the_persons_own_column_mapping_wins_over_the_heading(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    # A list of firms where the person column is "Name" and the firm is "Company".
    payload = {
        "entity": "companies",
        "mapping": {"name": "Company", "domain": "Website"},
        "rows": _rows(
            {"Name": "Asha Rao", "Company": "Acme Industries", "Website": "https://www.acme.example/about"},
        ),
    }

    res = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))
    assert res.json()["created"] == 1, res.text

    db_session.expire_all()
    company = db_session.query(Company).filter(Company.tenant_id == me.tenant_id).one()
    assert company.name == "Acme Industries", "the mapping said this column is the firm"
    assert company.domain == "acme.example", "the domain is the registrable part, lowercased"


async def test_a_company_already_here_is_a_duplicate_by_domain_or_by_name(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    db_session.add(Company(tenant_id=me.tenant_id, name="Acme Industries", domain="acme.example"))
    db_session.commit()

    payload = {
        "entity": "companies",
        "rows": _rows(
            {"Name": "Acme", "Domain": "https://ACME.example/"},
            {"Name": "acme industries"},
            {"Name": "Beta Works", "Domain": "beta.example"},
        ),
    }

    res = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))

    assert res.json()["created"] == 1
    assert res.json()["duplicates_skipped"] == 2


async def test_a_contact_is_linked_to_a_company_that_is_already_here(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    company = Company(tenant_id=me.tenant_id, name="Acme Industries", domain="acme.example")
    db_session.add(company)
    db_session.commit()

    payload = {
        "entity": "contacts",
        "rows": _rows(
            {"Name": "Asha Rao", "Email": "asha@buyer.example", "Company": "Acme Industries", "Title": "Buyer"},
            {"Name": "Vikram Shah", "Email": "vikram@buyer.example", "Company": "Unknown Firm"},
        ),
    }

    res = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))
    assert res.json()["created"] == 2
    assert res.json()["linked_to_company"] == 1, "one contact named a firm we already have"

    db_session.expire_all()
    link = db_session.query(ContactCompany).filter(ContactCompany.tenant_id == me.tenant_id).one()
    assert link.company_id == company.id
    assert link.title == "Buyer"


async def test_a_row_with_no_way_to_reach_the_person_is_refused_with_a_reason(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    payload = {
        "entity": "contacts",
        "rows": _rows(
            {"Name": "No Contact Details"},
            {"Name": "Bad Email", "Email": "not-an-address"},
            {"Name": "Short Phone", "Phone": "123"},
        ),
    }

    res = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))
    body = res.json()

    assert body["created"] == 0
    assert body["invalid_skipped"] == 3
    reasons = [row["reason"] for row in body["rows"]]
    assert "no email or phone" in reasons[0]
    assert "not an email address" in reasons[1]
    assert "not a phone number" in reasons[2]


async def test_an_unknown_entity_is_refused_in_words(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    res = await client.post(
        "/v1/api/imports/preview",
        json={"entity": "invoices", "rows": [{"Name": "x"}]},
        headers=headers_for(me),
    )
    assert res.status_code in (400, 422), res.text
    assert "contacts" in res.text


async def test_one_workspaces_rows_are_not_duplicates_of_anothers(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    other = make_workspace_user()
    db_session.add(Contact(tenant_id=other.tenant_id, name="Their Customer", email="shared@buyer.example", owner_id=other.id))
    db_session.commit()

    payload = {
        "entity": "contacts",
        "rows": _rows({"Name": "Our Customer", "Email": "shared@buyer.example"}),
    }

    res = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))

    assert res.json()["created"] == 1, "another workspace's customer is not a duplicate here"
    db_session.expire_all()
    assert db_session.query(Contact).filter(Contact.tenant_id == me.tenant_id).count() == 1


# ---------------------------------------------------------------------------
# Deals
# ---------------------------------------------------------------------------
#
# A deal hangs from a customer. The file names that customer; the import finds
# the one already here, and refuses the row when there is none, because inventing
# a customer from a spreadsheet cell is how a pipeline fills with people who do
# not exist.


def _lead_for(db, tenant_id: int, owner_id: int, name: str, email: str) -> int:
    from app.models.crm import Lead

    contact = Contact(tenant_id=tenant_id, name=name, email=email, owner_id=owner_id)
    db.add(contact)
    db.commit()
    db.refresh(contact)
    lead = Lead(tenant_id=tenant_id, name=name, email=email, contact_id=contact.id, owner_id=owner_id)
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead.id


async def test_a_deal_is_created_for_the_customer_the_file_names(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.models.crm import Deal

    me = make_workspace_user()
    lead_id = _lead_for(db_session, me.tenant_id, me.id, "Asha Rao", "asha@buyer.example")

    payload = {
        "entity": "deals",
        "rows": _rows(
            {"Customer": "asha@buyer.example", "Value": "1,200.50", "Stage": "negotiation"},
        ),
    }
    res = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))
    assert res.status_code == 200, res.text
    assert res.json()["created"] == 1

    db_session.expire_all()
    deal = db_session.query(Deal).filter(Deal.tenant_id == me.tenant_id).one()
    assert deal.lead_id == lead_id
    assert deal.value_cents == 120050, "a comma in the amount is a thousands separator"
    assert deal.stage == "negotiation"


async def test_a_deal_for_somebody_not_in_the_workspace_is_refused(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.models.crm import Deal

    me = make_workspace_user()
    # Somebody else's lead is here, so a resolver that falls back to "any lead"
    # would hang the stranger's deal on the wrong customer instead of refusing.
    _lead_for(db_session, me.tenant_id, me.id, "Somebody Else", "else@buyer.example")
    payload = {
        "entity": "deals",
        "rows": _rows({"Customer": "stranger@elsewhere.example", "Value": "500", "Stage": "new"}),
    }

    res = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))
    body = res.json()

    assert body["created"] == 0
    assert body["invalid_skipped"] == 1
    assert "no customer in this workspace matches" in body["rows"][0]["reason"]
    db_session.expire_all()
    assert db_session.query(Deal).filter(Deal.tenant_id == me.tenant_id).count() == 0


async def test_the_same_deal_imported_twice_is_one_deal(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.models.crm import Deal

    me = make_workspace_user()
    _lead_for(db_session, me.tenant_id, me.id, "Vikram Shah", "vikram@buyer.example")
    payload = {
        "entity": "deals",
        "rows": _rows({"Customer": "Vikram Shah", "Value": "900", "Stage": "proposal"}),
    }

    first = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))
    second = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))

    assert first.json()["created"] == 1
    assert second.json()["created"] == 0
    assert second.json()["duplicates_skipped"] == 1
    db_session.expire_all()
    assert db_session.query(Deal).filter(Deal.tenant_id == me.tenant_id).count() == 1


async def test_a_stage_this_product_does_not_have_is_refused_in_words(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _lead_for(db_session, me.tenant_id, me.id, "Meera Iyer", "meera@buyer.example")
    payload = {
        "entity": "deals",
        "rows": _rows(
            {"Customer": "meera@buyer.example", "Value": "700", "Stage": "hopeful"},
            {"Customer": "meera@buyer.example", "Value": "not money", "Stage": "won"},
        ),
    }

    res = await client.post("/v1/api/imports/commit", json=payload, headers=headers_for(me))
    reasons = [row["reason"] for row in res.json()["rows"]]

    assert res.json()["created"] == 0
    assert "is not a stage" in reasons[0] and "negotiation" in reasons[0]
    assert "is not an amount" in reasons[1]


async def test_an_amount_written_the_european_way_is_read_correctly(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.models.crm import Deal

    me = make_workspace_user()
    _lead_for(db_session, me.tenant_id, me.id, "Rahul Nair", "rahul@buyer.example")

    res = await client.post(
        "/v1/api/imports/commit",
        json={"entity": "deals", "rows": _rows({"Customer": "rahul@buyer.example", "Value": "1.200,50"})},
        headers=headers_for(me),
    )
    assert res.json()["created"] == 1, res.text

    db_session.expire_all()
    assert db_session.query(Deal).filter(Deal.tenant_id == me.tenant_id).one().value_cents == 120050
