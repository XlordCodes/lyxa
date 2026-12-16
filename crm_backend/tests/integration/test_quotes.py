# tests/integration/test_quotes.py
"""
Quotes: a price offered, and the one invoice it becomes.

The rules worth a test rather than a comment:

- a quote and the invoice it becomes agree on the total, because they are priced
  by the same arithmetic. Two documents that disagree is a customer on the phone;
- a quote converts once. A second attempt is refused and names the invoice the
  first one made, which is the difference between an audit trail and two
  invoices for one job;
- an unaccepted quote does not become an invoice, and an expired one cannot be
  accepted quietly;
- a quote belongs to one workspace: another workspace's id reads as not found;
- the issuer's own refusals - no place of supply, a currency that is not rupees -
  reach the person quoting as the same sentence, not a second version of it.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice
from app.models.quote import Quote
from app.models.tenant import Tenant

pytestmark = pytest.mark.asyncio

LINES = [
    {
        "description": "Offset printing, 4 colour",
        "quantity": "500",
        "unit_price": "12.50",
        "hsn_sac": "4911",
        "unit": "SHT",
        "tax_rate_bp": 1200,
    },
    {
        "description": "Lamination",
        "quantity": "500",
        "unit_price": "1.75",
        "hsn_sac": "4911",
        "unit": "SHT",
        "tax_rate_bp": 1800,
    },
]


def _contact(db: Session, tenant_id: int, owner_id: int, *, state: str = "29", name="Buyer") -> Contact:
    contact = Contact(
        tenant_id=tenant_id,
        name=name,
        phone=f"+1555{uuid.uuid4().int % 10**7:07d}",
        owner_id=owner_id,
        billing_state_code=state,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def _make_it_a_gst_workspace(db: Session, tenant_id: int) -> None:
    """A workspace that can issue: its own tax identity, rupees, and a home state."""
    tenant = db.get(Tenant, tenant_id)
    tenant.legal_name = tenant.legal_name or "Quoting Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.currency = "INR"
    db.commit()


async def _quote(client: AsyncClient, headers: dict, contact_id: int, **overrides) -> dict:
    body = {"contact_id": contact_id, "items": LINES}
    body.update(overrides)
    response = await client.post("/v1/api/quotes", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_a_quote_and_the_invoice_it_becomes_agree_on_the_total(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    The quote is priced by the invoice issuer's arithmetic, so the two documents
    cannot disagree about what the customer owes. Compared against a real issued
    invoice for the same lines rather than against numbers written here, because
    a hand-copied total would agree with itself and prove nothing.
    """
    _make_it_a_gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)

    quote = await _quote(client, auth_headers, contact.id)

    issued = await client.post(
        "/v1/api/finance/invoices/issue",
        json={"contact_id": contact.id, "items": LINES},
        headers=auth_headers,
    )
    assert issued.status_code == 201, issued.text
    invoice = issued.json()

    assert Decimal(quote["subtotal"]) == Decimal(str(invoice["subtotal"]))
    assert Decimal(quote["tax_total"]) == Decimal(str(invoice["tax_total"]))
    assert Decimal(quote["total_amount"]) == Decimal(str(invoice["total_amount"]))


async def test_an_accepted_quote_converts_once_and_the_second_attempt_names_the_invoice(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    Converting twice would bill the customer twice for one job. The refusal has to
    name the invoice that exists, or the person reading it has to go looking.
    """
    _make_it_a_gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, contact.id)

    accepted = await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "accepted"}, headers=auth_headers
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"

    first = await client.post(f"/v1/api/quotes/{quote['id']}/convert", headers=auth_headers)
    assert first.status_code == 200, first.text
    invoice_id = first.json()["invoice_id"]
    assert invoice_id is not None

    second = await client.post(f"/v1/api/quotes/{quote['id']}/convert", headers=auth_headers)
    assert second.status_code == 409, second.text
    assert str(invoice_id) in second.json()["detail"]

    # One invoice for one job: the count is the thing that would be wrong.
    count = (
        db_session.query(Invoice)
        .filter(Invoice.tenant_id == test_user.tenant_id, Invoice.contact_id == contact.id)
        .count()
    )
    assert count == 1


async def test_an_unaccepted_quote_does_not_become_an_invoice(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _make_it_a_gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, contact.id)

    response = await client.post(f"/v1/api/quotes/{quote['id']}/convert", headers=auth_headers)
    assert response.status_code == 409, response.text
    assert "accepted" in response.json()["detail"]

    assert (
        db_session.query(Invoice)
        .filter(Invoice.tenant_id == test_user.tenant_id, Invoice.contact_id == contact.id)
        .count()
        == 0
    )


async def test_an_expired_quote_cannot_be_accepted(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    Reviving a lapsed price without saying so is how a customer gets invoiced at
    a number that stopped being true.
    """
    _make_it_a_gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    quote = await _quote(client, auth_headers, contact.id, valid_until=yesterday)
    assert quote["is_expired"] is True

    response = await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "accepted"}, headers=auth_headers
    )
    assert response.status_code == 409, response.text
    assert "expired" in response.json()["detail"].lower()


async def test_quote_numbers_are_the_workspaces_own_serial(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    first = await _quote(client, auth_headers, contact.id)
    second = await _quote(client, auth_headers, contact.id)

    assert first["number"].endswith("/0001")
    assert second["number"].endswith("/0002")
    assert first["number"].startswith("Q/")


async def test_another_workspace_cannot_read_or_convert_a_quote(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session, make_workspace_user, headers_for
):
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, contact.id)
    await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "accepted"}, headers=auth_headers
    )

    stranger = make_workspace_user(role="member")
    read = await client.get(f"/v1/api/quotes/{quote['id']}", headers=headers_for(stranger))
    assert read.status_code == 404, read.text

    convert = await client.post(f"/v1/api/quotes/{quote['id']}/convert", headers=headers_for(stranger))
    assert convert.status_code == 404, convert.text

    # And nothing was issued for the stranger's workspace either.
    assert (
        db_session.query(Invoice).filter(Invoice.tenant_id == stranger.tenant_id).count() == 0
    )


async def test_a_viewer_reads_quotes_and_cannot_write_one(
    client: AsyncClient, test_user, db_session: Session, make_workspace_user, headers_for
):
    owner = make_workspace_user(role="member")
    contact = _contact(db_session, owner.tenant_id, owner.id)
    quote = await _quote(client, headers_for(owner), contact.id)

    viewer = make_workspace_user(role="viewer", tenant_id=owner.tenant_id)
    read = await client.get(f"/v1/api/quotes/{quote['id']}", headers=headers_for(viewer))
    assert read.status_code == 200, read.text

    write = await client.post(
        "/v1/api/quotes",
        json={"contact_id": contact.id, "items": LINES},
        headers=headers_for(viewer),
    )
    assert write.status_code == 403, write.text


async def test_a_quote_with_no_lines_is_refused(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    response = await client.post(
        "/v1/api/quotes", json={"contact_id": contact.id, "items": []}, headers=auth_headers
    )
    assert response.status_code == 400, response.text
    assert "at least one line" in response.json()["detail"]


async def test_the_issuers_refusal_reaches_the_person_quoting(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    A customer with no state on their address has no place of supply. The quote
    itself can be written; the conversion has to refuse and say what to fix, in
    the issuer's own words rather than a generic failure.
    """
    _make_it_a_gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id, state=None)
    quote = await _quote(client, auth_headers, contact.id)
    await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "accepted"}, headers=auth_headers
    )

    response = await client.post(f"/v1/api/quotes/{quote['id']}/convert", headers=auth_headers)
    assert response.status_code == 400, response.text
    assert "place of supply" in response.json()["detail"]

    # The quote is untouched by the refusal: it is still accepted and still owes
    # an invoice, so the person can fix the address and convert.
    row = db_session.get(Quote, quote["id"])
    db_session.refresh(row)
    assert row.status == "accepted"
    assert row.invoice_id is None


async def test_the_conversion_writes_an_audit_row_naming_the_invoice(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    from app.models.audit import AuditLog

    _make_it_a_gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, contact.id)
    await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "accepted"}, headers=auth_headers
    )
    converted = await client.post(f"/v1/api/quotes/{quote['id']}/convert", headers=auth_headers)
    assert converted.status_code == 200, converted.text

    rows = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.tenant_id == test_user.tenant_id,
            AuditLog.entity == "Quote",
            AuditLog.entity_id == quote["id"],
            AuditLog.action == "converted",
        )
        .all()
    )
    assert len(rows) == 1
    assert str(converted.json()["invoice_id"]) in str(rows[0].changes)


async def test_an_invoiced_quote_does_not_change_status_afterwards(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    _make_it_a_gst_workspace(db_session, test_user.tenant_id)
    contact = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, contact.id)
    await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "accepted"}, headers=auth_headers
    )
    await client.post(f"/v1/api/quotes/{quote['id']}/convert", headers=auth_headers)

    response = await client.patch(
        f"/v1/api/quotes/{quote['id']}/status", json={"status": "declined"}, headers=auth_headers
    )
    assert response.status_code == 409, response.text
    assert "invoice" in response.json()["detail"]
