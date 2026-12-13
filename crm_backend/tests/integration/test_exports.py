# tests/integration/test_exports.py
"""
CSV exports answer with the same rows the list beside them answers with.

Two things have to hold, and both are easy to get wrong quietly. The file must
carry the caller's workspace and nothing else, because a download is a copy of
the data that leaves the building. And it must follow the same filters as the
screen, or "export" silently means "export something else".
"""

import uuid

import pytest
from httpx import AsyncClient

from app.models.crm import Contact, Deal, Lead
from app.models.finance import Invoice


def _contact(db, tenant_id: int, owner_id: int, name: str) -> Contact:
    row = Contact(
        tenant_id=tenant_id,
        owner_id=owner_id,
        name=name,
        email=f"{uuid.uuid4().hex[:8]}@example.com",
    )
    db.add(row)
    db.commit()
    return row


def _lead(db, tenant_id: int, owner_id: int, status: str = "new") -> Lead:
    row = Lead(
        tenant_id=tenant_id,
        name=f"Lead {uuid.uuid4().hex[:6]}",
        owner_id=owner_id,
        status=status,
    )
    db.add(row)
    db.commit()
    return row


def _body_lines(res) -> list[str]:
    return [line for line in res.text.splitlines() if line.strip()]


@pytest.mark.asyncio
async def test_exports_hold_only_the_callers_workspace(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    other = make_workspace_user(name="Someone Else")

    _contact(db_session, me.tenant_id, me.id, "Mine")
    _contact(db_session, other.tenant_id, other.id, "Theirs")
    mine = _lead(db_session, me.tenant_id, me.id)
    theirs = _lead(db_session, other.tenant_id, other.id)
    db_session.add(Deal(tenant_id=me.tenant_id, lead_id=mine.id, value_cents=1000, seller_id=me.id))
    db_session.add(Deal(tenant_id=other.tenant_id, lead_id=theirs.id, value_cents=9999, seller_id=other.id))
    contact = db_session.query(Contact).filter(Contact.tenant_id == me.tenant_id).first()
    db_session.add(Invoice(tenant_id=me.tenant_id, contact_id=contact.id, total_amount=100, currency="INR"))
    db_session.commit()

    for path in ("/v1/api/contacts/export", "/v1/api/leads/export", "/v1/api/deals/export", "/v1/api/finance/invoices/export"):
        res = await client.get(path, headers=headers_for(me))
        assert res.status_code == 200, (path, res.text)
        assert "text/csv" in res.headers["content-type"], (path, res.headers)
        assert res.headers["content-disposition"].startswith("attachment;"), (path, res.headers)
        assert res.headers["x-export-truncated"] == "0", (path, res.headers)
        assert "Theirs" not in res.text, (path, "another workspace's row leaked into the file")
        # Header row plus one row of mine, never the other workspace's.
        assert len(_body_lines(res)) == 2, (path, res.text)

    res = await client.get("/v1/api/contacts/export", headers=headers_for(other))
    assert "Mine" not in res.text, res.text
    assert len(_body_lines(res)) == 2, res.text


@pytest.mark.asyncio
async def test_export_follows_the_list_filters(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    me = make_workspace_user()
    _lead(db_session, me.tenant_id, me.id, status="new")
    _lead(db_session, me.tenant_id, me.id, status="new")
    _lead(db_session, me.tenant_id, me.id, status="contacted")
    _contact(db_session, me.tenant_id, me.id, "Maya Fernandes")
    _contact(db_session, me.tenant_id, me.id, "Someone Else")

    res = await client.get("/v1/api/leads/export?statuses=new", headers=headers_for(me))
    assert res.status_code == 200, res.text
    lines = _body_lines(res)
    assert len(lines) == 3, res.text  # header + two new leads
    assert all(line.split(",")[4] == "new" for line in lines[1:]), res.text

    res = await client.get("/v1/api/contacts/export?q=Maya", headers=headers_for(me))
    assert res.status_code == 200, res.text
    assert "Maya Fernandes" in res.text, res.text
    assert "Someone Else" not in res.text, res.text


@pytest.mark.asyncio
async def test_export_needs_a_session(client: AsyncClient):
    for path in ("/v1/api/contacts/export", "/v1/api/leads/export", "/v1/api/deals/export", "/v1/api/finance/invoices/export"):
        res = await client.get(path)
        assert res.status_code == 401, (path, res.status_code)


@pytest.mark.asyncio
async def test_a_name_that_looks_like_a_formula_is_exported_as_text(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    A contact named "=HYPERLINK(...)" used to export verbatim, and a spreadsheet
    evaluates it on open. Anyone who can create a contact could plant a formula
    for the person who exports the list.
    """
    from app.models.crm import Contact

    me = make_workspace_user()
    db_session.add(
        Contact(
            tenant_id=me.tenant_id,
            name='=HYPERLINK("http://evil.example/x","Click me")',
            email="formula@export.example",
            owner_id=me.id,
        )
    )
    db_session.add(
        Contact(tenant_id=me.tenant_id, name="-1+1", email="minus@export.example", owner_id=me.id)
    )
    db_session.commit()

    res = await client.get("/v1/api/contacts/export", headers=headers_for(me))
    assert res.status_code == 200, res.text
    body = res.text
    assert "'=HYPERLINK" in body, body
    assert "\n=HYPERLINK" not in body, "the formula must not start a cell unquoted"
    assert "'-1+1" in body, body


# The export used to build the whole file in memory before sending a byte.
# These two tests watch the body directly: a page must not be fetched until the
# response is being written, and each chunk must carry one page, not the file.
def _page_generator(pages, seen):
    for index, page in enumerate(pages):
        seen.append(index)
        yield page


async def _page_generator_async(pages, seen):
    for index, page in enumerate(pages):
        seen.append(index)
        yield page


@pytest.mark.asyncio
async def test_the_sync_export_body_writes_one_page_at_a_time():
    from app.api.exports import _csv_response

    seen = []
    pages = [[(1, "a"), (2, "b")], [(3, "c")], [(4, "d")]]
    response = _csv_response(
        "contacts.csv",
        ["id", "name"],
        _page_generator(pages, seen),
        lambda row: row,
        False,
    )

    assert seen == [], "no page should be read before the body is written"

    body = response.body_iterator
    first = await body.__anext__()
    assert first.decode().strip() == "id,name"
    assert seen == [], "the header alone should not pull a page"

    second = await body.__anext__()
    assert second.decode().strip().splitlines() == ["1,a", "2,b"]
    assert seen == [0], "exactly one page should be read per chunk"

    third = await body.__anext__()
    assert third.decode().strip().splitlines() == ["3,c"]
    assert seen == [0, 1]


@pytest.mark.asyncio
async def test_the_async_export_body_writes_one_page_at_a_time():
    from app.api.exports import _csv_response

    seen = []
    pages = [[(1, "a")], [(2, "b")]]
    response = _csv_response(
        "contacts.csv",
        ["id", "name"],
        _page_generator_async(pages, seen),
        lambda row: row,
        False,
    )

    body = response.body_iterator
    assert (await body.__anext__()).decode().strip() == "id,name"
    assert seen == []
    assert (await body.__anext__()).decode().strip().splitlines() == ["1,a"]
    assert seen == [0]
    assert (await body.__anext__()).decode().strip().splitlines() == ["2,b"]
    assert seen == [0, 1]


@pytest.mark.asyncio
async def test_the_invoice_export_carries_the_serial_and_the_tax(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    An issued invoice exports with the number a buyer quotes and the tax split.

    The export was written when an invoice was only a record of somebody else's
    document, so it carried a total and nothing about tax. A workspace that
    exports its invoices lost the whole GST side of them.
    """
    from decimal import Decimal as D

    from app.models.tenant import Tenant

    me = make_workspace_user()
    tenant = db_session.query(Tenant).filter(Tenant.id == me.tenant_id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.currency = "INR"
    db_session.commit()

    contact = _contact(db_session, me.tenant_id, me.id, "Exported Buyer")
    contact.billing_state_code = "29"
    db_session.commit()

    from datetime import datetime, timezone

    from app.services import invoice_issue
    from app.services.invoice_issue import IssueLine

    invoice = invoice_issue.issue(
        db_session,
        me.tenant_id,
        contact.id,
        [IssueLine("Consulting", D("1"), D("1000.00"), "998311", "HRS", 1800)],
        now=datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc),
    )

    res = await client.get("/v1/api/finance/invoices/export", headers=headers_for(me))
    assert res.status_code == 200, res.text
    lines = _body_lines(res)
    header = lines[0].split(",")
    row = lines[1].split(",")

    for column in (
        "invoice_number",
        "financial_year",
        "issued_at",
        "place_of_supply_state_code",
        "tax_treatment",
        "subtotal",
        "tax_total",
    ):
        assert column in header, (column, header)

    record = dict(zip(header, row))
    assert record["invoice_number"] == invoice.invoice_number
    assert record["tax_treatment"] == "inter_state"
    assert record["place_of_supply_state_code"] == "29"
    assert D(record["subtotal"]) == D("1000.00")
    assert D(record["tax_total"]) == D("180.00")
    assert D(record["total_amount"]) == D("1180.00")
