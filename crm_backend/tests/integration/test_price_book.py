# tests/integration/test_price_book.py
"""
The prices a workspace sells at, and a quote line that reads them.

The class this guards: a price typed twice. Before the book, the same service was
a different number on the next quote, and nothing noticed. A line that names a
book item now takes the book's price, tax rate, unit and code - and a line whose
price disagrees with the book is refused with both numbers, rather than quietly
re-priced, because a total that changes without being said is one the customer
finds out about first.
"""
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.core.roles import ROLE_MEMBER, ROLE_VIEWER
from app.models.crm import Contact
from app.models.price_book import PriceBookItem

pytestmark = pytest.mark.asyncio


def _contact(db: Session, tenant_id: int, owner_id: int) -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name="Buyer",
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=owner_id,
        billing_state_code="29",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def _item(client: AsyncClient, headers: dict, **overrides) -> dict:
    body = {
        "name": "Offset printing, 4 colour",
        "sku": "PRINT-4C",
        "unit_price": "12.50",
        "tax_rate_bp": 1200,
        "unit": "SHT",
        "hsn_sac": "4911",
        **overrides,
    }
    response = await client.post("/v1/api/price-book", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_a_line_takes_its_price_from_the_book(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    headers = headers_for(member)
    item = await _item(client, headers)
    contact = _contact(db_session, tenant.id, member.id)

    quoted = await client.post(
        "/v1/api/quotes",
        json={
            "contact_id": contact.id,
            "items": [
                {
                    "description": "Offset printing",
                    "quantity": "100",
                    "unit_price": "12.50",
                    "price_book_item_id": item["id"],
                }
            ],
        },
        headers=headers,
    )
    assert quoted.status_code == 201, quoted.text
    detail = await client.get(f"/v1/api/quotes/{quoted.json()['id']}", headers=headers)
    line = detail.json()["items"][0]
    # The tax rate, unit and code came from the book, not from the payload.
    assert line["tax_rate_bp"] == 1200
    assert line["unit"] == "SHT"
    assert line["hsn_sac"] == "4911"


async def test_a_line_that_disagrees_with_the_book_is_refused_with_both_prices(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    """A total that changes without being said is one the customer finds out about first."""
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    headers = headers_for(member)
    item = await _item(client, headers)
    contact = _contact(db_session, tenant.id, member.id)

    refused = await client.post(
        "/v1/api/quotes",
        json={
            "contact_id": contact.id,
            "items": [
                {
                    "description": "Offset printing",
                    "quantity": "100",
                    "unit_price": "9.00",
                    "price_book_item_id": item["id"],
                }
            ],
        },
        headers=headers,
    )
    assert refused.status_code == 422, refused.text
    detail = refused.json()["detail"]
    assert "12.50" in detail and "9.00" in detail


async def test_another_workspaces_price_is_not_usable(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    item = await _item(client, headers_for(member))
    contact = _contact(db_session, tenant.id, member.id)

    stranger = make_workspace_user(role=ROLE_MEMBER, name="Stranger")
    stranger_headers = headers_for(stranger)
    stranger_contact = _contact(db_session, stranger.tenant_id, stranger.id)

    refused = await client.post(
        "/v1/api/quotes",
        json={
            "contact_id": stranger_contact.id,
            "items": [
                {
                    "description": "Offset printing",
                    "quantity": "1",
                    "unit_price": "12.50",
                    "price_book_item_id": item["id"],
                }
            ],
        },
        headers=stranger_headers,
    )
    made_up = await client.post(
        "/v1/api/quotes",
        json={
            "contact_id": stranger_contact.id,
            "items": [
                {
                    "description": "Offset printing",
                    "quantity": "1",
                    "unit_price": "12.50",
                    "price_book_item_id": 999999,
                }
            ],
        },
        headers=stranger_headers,
    )
    assert refused.status_code == made_up.status_code == 404
    assert refused.json()["detail"] == made_up.json()["detail"]


async def test_a_removed_price_cannot_price_a_new_line(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    headers = headers_for(member)
    item = await _item(client, headers)
    contact = _contact(db_session, tenant.id, member.id)

    removed = await client.delete(f"/v1/api/price-book/{item['id']}", headers=headers)
    assert removed.status_code == 200, removed.text

    refused = await client.post(
        "/v1/api/quotes",
        json={
            "contact_id": contact.id,
            "items": [
                {
                    "description": "Offset printing",
                    "quantity": "1",
                    "unit_price": "12.50",
                    "price_book_item_id": item["id"],
                }
            ],
        },
        headers=headers,
    )
    assert refused.status_code == 404, refused.text


async def test_a_viewer_reads_the_prices_and_changes_nothing(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace
):
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    viewer = make_workspace_user(role=ROLE_VIEWER, tenant_id=tenant.id, name="Viewer")
    await _item(client, headers_for(member))

    listed = await client.get("/v1/api/price-book", headers=headers_for(viewer))
    assert listed.status_code == 200, listed.text
    assert [row["sku"] for row in listed.json()] == ["PRINT-4C"]

    refused = await client.post(
        "/v1/api/price-book",
        json={"name": "Lamination", "unit_price": "1.75"},
        headers=headers_for(viewer),
    )
    assert refused.status_code == 403, refused.text


async def test_one_code_per_item(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace
):
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    headers = headers_for(member)
    await _item(client, headers)

    again = await client.post(
        "/v1/api/price-book",
        json={"name": "Same code", "sku": "PRINT-4C", "unit_price": "3.00"},
        headers=headers,
    )
    assert again.status_code == 409, again.text


async def _issuable_workspace(db_session: Session, tenant_id: int) -> None:
    """A workspace that can issue: its own tax identity, rupees, and a home state."""
    from app.models.tenant import Tenant

    tenant = db_session.get(Tenant, tenant_id)
    tenant.legal_name = tenant.legal_name or "Quoting Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.currency = "INR"
    db_session.commit()


async def test_an_invoice_line_takes_its_price_and_code_from_the_book(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    """The document that asks for money reads the same book the offer did."""
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    headers = headers_for(member)
    await _issuable_workspace(db_session, tenant.id)
    item = await _item(client, headers)
    contact = _contact(db_session, tenant.id, member.id)

    issued = await client.post(
        "/v1/api/finance/invoices/issue",
        json={
            "contact_id": contact.id,
            "items": [
                {
                    "description": "Offset printing",
                    "quantity": "10",
                    "unit_price": "12.50",
                    "tax_rate_bp": 0,
                    "price_book_item_id": item["id"],
                }
            ],
        },
        headers=headers,
    )
    assert issued.status_code == 201, issued.text
    detail = await client.get(f"/v1/api/finance/invoices/{issued.json()['id']}", headers=headers)
    line = detail.json()["items"][0]
    # The book supplied the code, the unit and the rate the payload left out.
    assert line["hsn_sac"] == "4911"
    assert line["unit"] == "SHT"
    assert line["tax_rate_bp"] == 1200


async def test_an_invoice_line_that_disagrees_with_the_book_is_refused(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    headers = headers_for(member)
    await _issuable_workspace(db_session, tenant.id)
    item = await _item(client, headers)
    contact = _contact(db_session, tenant.id, member.id)

    refused = await client.post(
        "/v1/api/finance/invoices/issue",
        json={
            "contact_id": contact.id,
            "items": [
                {
                    "description": "Offset printing",
                    "quantity": "10",
                    "unit_price": "9.00",
                    "tax_rate_bp": 0,
                    "price_book_item_id": item["id"],
                }
            ],
        },
        headers=headers,
    )
    assert refused.status_code == 422, refused.text
    detail = str(refused.json()["detail"])
    assert "12.50" in detail and "9.00" in detail


async def test_a_line_with_no_code_and_no_book_item_is_refused(
    client: AsyncClient, headers_for, make_workspace_user, test_workspace, db_session: Session
):
    """Either the line carries its code and unit, or it names an item that does."""
    tenant, _roles = test_workspace
    member = make_workspace_user(role=ROLE_MEMBER, tenant_id=tenant.id, name="Member")
    headers = headers_for(member)
    await _issuable_workspace(db_session, tenant.id)
    contact = _contact(db_session, tenant.id, member.id)

    refused = await client.post(
        "/v1/api/finance/invoices/issue",
        json={
            "contact_id": contact.id,
            "items": [
                {
                    "description": "Offset printing",
                    "quantity": "10",
                    "unit_price": "12.50",
                    "tax_rate_bp": 0,
                }
            ],
        },
        headers=headers,
    )
    assert refused.status_code == 422, refused.text
    assert "HSN" in str(refused.json()["detail"])
