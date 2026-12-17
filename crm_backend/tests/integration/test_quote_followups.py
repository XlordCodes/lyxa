# tests/integration/test_quote_followups.py
"""
Three things a quote chain got wrong.

- The chain stopped at one revision: any quote carrying a supersedes_id was
  refused, even when nothing newer existed, so a third set of terms was
  impossible and the sentence told you to revise the quote you were revising.
- A discarded draft's number was reused, because numbering counted the
  workspace's quotes and added one: two documents, one number.
- "Quote draft #1 is draft." A draft is not a state it has finished being in.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models.crm import Contact
from app.models.quote import Quote

pytestmark = pytest.mark.asyncio

LINES = [{"description": "Design work", "quantity": "1", "unit_price": "1000.00", "tax_rate_bp": 1800}]


def _contact(db: Session, tenant_id: int, owner_id: int) -> Contact:
    row = Contact(
        tenant_id=tenant_id,
        name=f"Quote Buyer {uuid.uuid4().hex[:4]}",
        email=f"{uuid.uuid4().hex[:8]}@test.com",
        owner_id=owner_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


async def _quote(client: AsyncClient, auth_headers: dict, contact_id: int) -> dict:
    response = await client.post(
        "/v1/api/quotes",
        json={"contact_id": contact_id, "items": LINES},
        headers=auth_headers,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def test_a_third_set_of_terms_is_a_revision_of_the_revision(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    first = await _quote(client, auth_headers, buyer.id)
    await client.patch(
        f"/v1/api/quotes/{first['id']}/status", json={"status": "accepted"}, headers=auth_headers
    )

    second = await client.post(f"/v1/api/quotes/{first['id']}/revise", headers=auth_headers)
    assert second.status_code == 201, second.text
    second_body = second.json()

    # The chain used to stop here: the second quote carries a supersedes_id, and
    # every quote carrying one was refused.
    third = await client.post(f"/v1/api/quotes/{second_body['id']}/revise", headers=auth_headers)
    assert third.status_code == 201, third.text
    third_body = third.json()

    assert third_body["supersedes_id"] == second_body["id"]
    assert third_body["number"] not in (first["number"], second_body["number"])


async def test_a_discarded_number_is_never_issued_again(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)

    discarded = []
    for _ in range(2):
        quote = await _quote(client, auth_headers, buyer.id)
        discarded.append(quote["number"])
        response = await client.delete(
            f"/v1/api/quotes/{quote['id']}",
            headers={**auth_headers, "X-Confirm-Password": "SecurePass123!"},
        )
        assert response.status_code == 204, response.text

    after = await _quote(client, auth_headers, buyer.id)

    assert len(set(discarded)) == 2, f"two drafts were given the same number: {discarded}"
    assert after["number"] not in discarded, (
        f"a discarded number came back: {after['number']} in {discarded}"
    )


async def test_a_numberless_draft_reads_as_a_sentence(
    client: AsyncClient, auth_headers: dict, test_user, db_session: Session
):
    buyer = _contact(db_session, test_user.tenant_id, test_user.id)
    quote = await _quote(client, auth_headers, buyer.id)

    # A quote written before numbering existed has no number.
    row = db_session.get(Quote, quote["id"])
    row.number = None
    db_session.commit()

    refused = await client.post(f"/v1/api/quotes/{quote['id']}/convert", headers=auth_headers)

    assert refused.status_code == 409, refused.text
    said = refused.json()["error"]["message"]
    assert "is still a draft" in said, said
    assert "is draft." not in said, said
