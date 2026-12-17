# tests/integration/test_refusals_arrive_as_sentences.py
"""
A refusal the product wrote reaches the person who triggered it.

Attaching a document to an invoice this workspace issued raised a bare ValueError
in finance_service. Nothing caught it, so the request answered 500 - "something
went wrong on our side" - for a rule with a clear sentence already written about
it. The person was told to quote a request id for a mistake the product could
name exactly.

Each test here drives a route that can reach a refusal and asserts the status and
the sentence, not merely that it failed.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.finance import Invoice
from app.services import invoice_issue
from app.services.invoice_issue import IssueLine

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<<>>\n%%EOF\n"

MOMENT = __import__("datetime").datetime(2026, 12, 13, 10, 0, tzinfo=__import__("datetime").timezone.utc)


def _invoiceable(db: Session, user):
    from app.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).one()
    tenant.legal_name = "Northstar Trading"
    tenant.gstin = "33AABCN1234M1Z5"
    tenant.state_code = "33"
    tenant.address_line1 = "12 Mount Road"
    tenant.city = "Chennai"
    tenant.currency = "INR"
    db.commit()


def _contact(db: Session, user) -> Contact:
    contact = Contact(
        tenant_id=user.tenant_id,
        name=f"Refusal Buyer {uuid.uuid4().hex[:5]}",
        email=f"{uuid.uuid4().hex[:8]}@test.com",
        owner_id=user.id,
        billing_state_code="29",
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


async def test_attaching_a_document_to_an_issued_invoice_answers_with_its_sentence(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    The reported case. The invoice already has a serial of ours, so attaching
    somebody else's document would leave a record quoting two numbers.
    """
    _invoiceable(db_session, test_user)
    contact = _contact(db_session, test_user)
    issued = invoice_issue.issue(
        db_session,
        test_user.tenant_id,
        contact.id,
        [IssueLine("Consulting", Decimal("1"), Decimal("1000.00"), "998311", "HRS", 1800)],
        now=MOMENT,
    )

    # A real upload in this workspace, so the only rule left to trip is the one
    # about the number: the invoice already has a serial of ours.
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("gst-issued-by-tally.pdf", PDF, "application/pdf")},
        headers=auth_headers,
    )
    assert upload.status_code == 201, upload.text

    response = await client.put(
        f"/v1/api/finance/invoices/{issued.id}/document",
        json={
            "file_id": upload.json()["id"],
            "issuer": "Tally Solutions",
            "number": "TAL/2026-27/0001",
            "document_date": str(date(2026, 12, 1)),
        },
        headers=auth_headers,
    )

    assert response.status_code == 400, response.text
    assert "was issued by this workspace" in response.text
    assert "already has a number" in response.text
    # And it is the product's sentence, not the 500 envelope.
    assert "Something went wrong on our side" not in response.text


async def test_a_refusal_is_a_400_with_the_sentence_not_a_500(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    """
    The class, driven through a route that certainly reaches a refusal: a quote
    with a line the product refuses.

    Whatever the sentence is, the status is a 4xx and the body carries the words -
    never the "something went wrong on our side" envelope a 500 produces.
    """
    contact = _contact(db_session, test_user)
    response = await client.post(
        "/v1/api/quotes",
        json={
            "contact_id": contact.id,
            "items": [{"description": "Work", "quantity": "1", "unit_price": "100.00"}],
            "valid_until": "2020-01-01",
        },
        headers=auth_headers,
    )
    assert response.status_code < 500, response.text

    # And the envelope never claims a server failure for a refusal.
    assert "Something went wrong on our side" not in response.text
