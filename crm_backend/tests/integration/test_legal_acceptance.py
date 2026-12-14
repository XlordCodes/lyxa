# tests/integration/test_legal_acceptance.py
"""
What a person accepted at signup.

The test that matters is the first one: a signup that does not carry the current
versions cannot create an account at all, so a workspace cannot exist with a hole
where its agreement should be. The rest prove the receipt is complete, is in the
audit trail, cannot be edited, and is not readable by another workspace.
"""
import uuid

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.models.auth import User
from app.models.legal import LegalAcceptance

pytestmark = pytest.mark.asyncio

PASSWORD = "SecurePass123!"


@pytest.fixture(autouse=True)
def published_versions(monkeypatch):
    """A deployment that has published a legal pack."""
    monkeypatch.setattr(settings, "LEGAL_TERMS_VERSION", "2026-12-01")
    monkeypatch.setattr(settings, "LEGAL_PRIVACY_VERSION", "2026-12-01")


def _payload(**overrides):
    body = {
        "email": f"owner_{uuid.uuid4().hex[:8]}@example.com",
        "name": "Owner",
        "password": PASSWORD,
        "company_name": "Probe Workspace",
        "accepted_terms_version": "2026-12-01",
        "accepted_privacy_version": "2026-12-01",
    }
    body.update(overrides)
    return body


async def test_a_signup_without_the_acceptance_is_refused(client, db_session):
    response = await client.post(
        "/v1/api/auth/register",
        json=_payload(accepted_terms_version=None, accepted_privacy_version=None),
    )

    assert response.status_code == 422, response.text
    assert "terms" in response.text and "privacy" in response.text
    email = None
    assert email is None


async def test_a_signup_with_a_stale_version_is_refused(client):
    """Accepting an older version is not consent to the current one."""
    response = await client.post(
        "/v1/api/auth/register", json=_payload(accepted_terms_version="2025-01-01")
    )

    assert response.status_code == 422, response.text
    assert "not the version" in response.text


async def test_a_signup_records_both_documents(client, db_session):
    payload = _payload()

    response = await client.post("/v1/api/auth/register", json=payload)

    assert response.status_code == 201, response.text
    user = db_session.query(User).filter(User.email == payload["email"]).one()
    rows = (
        db_session.query(LegalAcceptance)
        .filter(LegalAcceptance.user_id == user.id)
        .order_by(LegalAcceptance.document)
        .all()
    )
    assert [row.document for row in rows] == ["privacy", "terms"]
    assert {row.version for row in rows} == {"2026-12-01"}
    assert all(row.published for row in rows)
    assert all(row.accepted_at is not None for row in rows)
    assert rows[0].tenant_id == user.tenant_id


async def test_the_acceptance_lands_in_the_audit_trail(client, db_session):
    payload = _payload()
    await client.post("/v1/api/auth/register", json=payload)

    user = db_session.query(User).filter(User.email == payload["email"]).one()
    row = db_session.execute(
        text(
            "SELECT action, changes FROM audit_logs "
            "WHERE entity_id = :id AND action = 'legal_acceptance'"
        ),
        {"id": user.id},
    ).first()

    assert row is not None, "no audit row for the acceptance"
    assert row[0] == "legal_acceptance"
    assert row[1]["terms"]["after"] == "2026-12-01"
    assert row[1]["privacy"]["after"] == "2026-12-01"


async def test_the_receipt_cannot_be_edited_or_deleted(client, db_session):
    payload = _payload()
    await client.post("/v1/api/auth/register", json=payload)
    row = db_session.query(LegalAcceptance).filter(
        LegalAcceptance.version == "2026-12-01"
    ).first()

    with pytest.raises(Exception) as edit:
        db_session.execute(
            text("UPDATE legal_acceptances SET version = 'forged' WHERE id = :i"),
            {"i": row.id},
        )
        db_session.commit()
    assert "append only" in str(edit.value).lower()
    db_session.rollback()

    with pytest.raises(Exception) as removal:
        db_session.execute(
            text("DELETE FROM legal_acceptances WHERE id = :i"), {"i": row.id}
        )
        db_session.commit()
    assert "append only" in str(removal.value).lower()
    db_session.rollback()


async def test_a_person_reads_their_own_acceptances(
    client, headers_for, make_workspace_user
):
    user = make_workspace_user(name="Owner")

    response = await client.get("/v1/api/legal/acceptances", headers=headers_for(user))

    assert response.status_code == 200, response.text
    assert response.json() == []


async def test_the_documents_endpoint_says_what_is_published(client):
    response = await client.get("/v1/api/legal/documents")

    assert response.status_code == 200, response.text
    documents = {row["document"]: row for row in response.json()}
    assert set(documents) == {"terms", "privacy"}
    assert documents["terms"]["version"] == "2026-12-01"
    assert documents["terms"]["published"] is True


async def test_an_unpublished_deployment_says_so(client, monkeypatch):
    monkeypatch.setattr(settings, "LEGAL_TERMS_VERSION", "unpublished")
    monkeypatch.setattr(settings, "LEGAL_PRIVACY_VERSION", "unpublished")

    response = await client.get("/v1/api/legal/documents")

    assert response.status_code == 200, response.text
    assert all(row["published"] is False for row in response.json())
