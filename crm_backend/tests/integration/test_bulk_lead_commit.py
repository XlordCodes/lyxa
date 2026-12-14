# tests/integration/test_bulk_lead_commit.py
"""
A bulk write that fails says so, and says the truth.

The bulk lead routes answer 500 through the unhandled-exception handler, whose
default sentence says nothing about what happened. For a batch import that is
the one thing the caller needs to know: is a half-imported batch sitting in the
workspace? The routes now answer "nothing was applied", and these tests hold
them to it - the service commits once, at the end, so a failure in either the
leads or the activity entry leaves the database untouched.
"""

import pytest
from sqlalchemy.exc import OperationalError

from app.models.crm import Lead
from app.services.lead_service import LeadService


def test_a_failed_activity_write_leaves_no_leads_behind(db_session, test_user, monkeypatch):
    """The atomicity the message claims, proved by failing the second half."""
    from app.schemas.crm import LeadCreate

    service = LeadService(db_session)

    def boom(*args, **kwargs):
        raise OperationalError("insert activity", {}, Exception("audit table unavailable"))

    monkeypatch.setattr(service.audit_service, "post_activity", boom)

    before = db_session.query(Lead).filter(Lead.tenant_id == test_user.tenant_id).count()

    with pytest.raises(OperationalError):
        service.bulk_create_leads(
            tenant_id=test_user.tenant_id,
            owner_id=test_user.id,
            leads_data=[LeadCreate(name="Ada", email="ada@example.com")],
            consent_basis="customer_provided",
        )

    db_session.rollback()
    after = db_session.query(Lead).filter(Lead.tenant_id == test_user.tenant_id).count()
    assert after == before, "the leads were committed before the failure: the 500 would be lying"


@pytest.mark.asyncio
async def test_a_failed_import_answers_500_saying_nothing_was_applied(
    client, db_session, test_user, auth_headers, monkeypatch
):
    def boom(self, *args, **kwargs):
        raise OperationalError("insert leads", {}, Exception("deadlock detected"))

    monkeypatch.setattr(LeadService, "bulk_create_leads", boom)

    response = await client.post(
        "/v1/api/leads/bulk-import",
        json={
            "leads": [{"name": "Ada", "email": "ada@example.com"}],
            "consent_basis": "customer_provided",
        },
        headers=auth_headers,
    )

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["message"] == "The import failed and nothing was applied."
    # The generic 500 sentence must not have leaked driver text.
    assert "deadlock" not in response.text
    assert "insert leads" not in response.text


@pytest.mark.asyncio
async def test_a_500_detail_outside_the_allowlist_is_still_replaced(
    client, db_session, test_user, auth_headers, monkeypatch
):
    """The allowlist must not become a way to leak driver text into a body."""
    from fastapi import HTTPException

    def leaky(self, *args, **kwargs):
        raise HTTPException(
            status_code=500,
            detail="psycopg2: password authentication failed for user 'crm'",
        )

    monkeypatch.setattr(LeadService, "bulk_create_leads", leaky)

    response = await client.post(
        "/v1/api/leads/bulk-import",
        json={
            "leads": [{"name": "Ada", "email": "ada@example.com"}],
            "consent_basis": "customer_provided",
        },
        headers=auth_headers,
    )

    assert response.status_code == 500
    assert "password authentication" not in response.text
    assert response.json()["error"]["message"].startswith("Something went wrong on our side.")
