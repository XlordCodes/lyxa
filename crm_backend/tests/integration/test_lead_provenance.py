# tests/integration/test_lead_provenance.py
"""
What an imported row can say about itself.

A CSV import turns somebody else's list into rows this product will message. The
receipt has to be written when the rows are, in the same transaction, and an
import that cannot name its basis is refused rather than messaged later.
"""

import pytest
from sqlalchemy import text

from app.models.lead_provenance import LeadProvenance

pytestmark = pytest.mark.asyncio


def _rows(count: int):
    return [
        {
            "name": f"Imported {index}",
            "email": f"imported{index}@example.com",
            "phone": f"+91900000{index:04d}",
            "source_line": index + 2,
        }
        for index in range(count)
    ]


async def test_an_import_writes_one_receipt_per_row(client, auth_headers, db_session, test_user):
    response = await client.post(
        "/v1/api/leads/bulk-import",
        json={
            "leads": _rows(2),
            "consent_basis": "customer_provided",
            "source_file": "march-list.csv",
        },
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["imported_count"] == 2

    rows = (
        db_session.query(LeadProvenance)
        .filter(LeadProvenance.tenant_id == test_user.tenant_id)
        .order_by(LeadProvenance.source_line)
        .all()
    )
    assert len(rows) == 2
    assert [row.source_line for row in rows] == [2, 3]
    assert all(row.source == "csv_import" for row in rows)
    assert all(row.source_file == "march-list.csv" for row in rows)
    assert all(row.consent_basis == "customer_provided" for row in rows)
    assert all(row.imported_by == test_user.id for row in rows)
    assert all(row.imported_at is not None for row in rows)


async def test_an_import_without_a_basis_is_refused(client, auth_headers, db_session, test_user):
    response = await client.post(
        "/v1/api/leads/bulk-import",
        json={"leads": _rows(1), "source_file": "march-list.csv"},
        headers=auth_headers,
    )
    assert response.status_code == 422, response.text

    rows = (
        db_session.query(LeadProvenance)
        .filter(LeadProvenance.tenant_id == test_user.tenant_id)
        .all()
    )
    assert rows == []


async def test_a_basis_nobody_offers_is_refused(client, auth_headers):
    response = await client.post(
        "/v1/api/leads/bulk-import",
        json={"leads": _rows(1), "consent_basis": "we found it"},
        headers=auth_headers,
    )
    assert response.status_code == 422


async def test_a_duplicate_writes_no_second_receipt(client, auth_headers, db_session, test_user):
    payload = {
        "leads": _rows(1),
        "consent_basis": "existing_relationship",
        "source_file": "march-list.csv",
    }
    first = await client.post("/v1/api/leads/bulk-import", json=payload, headers=auth_headers)
    assert first.status_code == 201, first.text
    second = await client.post("/v1/api/leads/bulk-import", json=payload, headers=auth_headers)
    assert second.status_code == 201, second.text
    assert second.json()["duplicates_skipped"] == 1

    rows = (
        db_session.query(LeadProvenance)
        .filter(LeadProvenance.tenant_id == test_user.tenant_id)
        .all()
    )
    assert len(rows) == 1


def test_a_receipt_cannot_be_edited_or_deleted(db_session, test_user):
    from app.models.crm import Lead

    lead = Lead(tenant_id=test_user.tenant_id, owner_id=test_user.id, name="Receipt Owner")
    db_session.add(lead)
    db_session.flush()
    receipt = LeadProvenance(
        tenant_id=test_user.tenant_id,
        lead_id=lead.id,
        source="csv_import",
        source_file="march-list.csv",
        source_line=2,
        consent_basis="customer_provided",
        imported_by=test_user.id,
    )
    db_session.add(receipt)
    db_session.commit()

    for statement in (
        "UPDATE lead_provenance SET consent_basis = 'shared_list' WHERE id = :id",
        "DELETE FROM lead_provenance WHERE id = :id",
    ):
        with pytest.raises(Exception):
            db_session.execute(text(statement), {"id": receipt.id})
            db_session.commit()
        db_session.rollback()
