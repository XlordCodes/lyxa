# tests/integration/test_leads_bulk_import.py
"""
Importing leads says what it actually did.

A file with two identical rows, or the same file twice, used to double the list
and answer "imported N new leads": true about rows inserted, misleading about
what they meant. A lead is a duplicate of another in this workspace when its
email or its phone matches.
"""

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

async def test_importing_the_same_file_twice_does_not_double_the_list(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The import used to insert every row and answer "imported N new leads".

    The message was true about rows inserted and misleading about what they
    meant: the same file twice doubled the list, and nothing said so.
    """
    from app.models.crm import Lead

    me = make_workspace_user()
    payload = {
        "consent_basis": "customer_provided",
        "source_file": "list.csv",
        "leads": [
            {"name": "Asha Rao", "email": "asha@buyer.example", "phone": "+919400020001"},
            {"name": "Vikram Shah", "email": "vikram@buyer.example", "phone": "+919400020002"},
        ]
    }

    first = await client.post("/v1/api/leads/bulk-import", json=payload, headers=headers_for(me))
    assert first.status_code == 201, first.text
    assert first.json()["imported_count"] == 2
    assert first.json()["duplicates_skipped"] == 0

    second = await client.post("/v1/api/leads/bulk-import", json=payload, headers=headers_for(me))
    assert second.status_code == 201, second.text
    assert second.json()["imported_count"] == 0, second.text
    assert second.json()["duplicates_skipped"] == 2, second.text

    db_session.expire_all()
    assert db_session.query(Lead).filter(Lead.tenant_id == me.tenant_id).count() == 2


async def test_a_duplicate_inside_one_file_is_reported_not_inserted_twice(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.models.crm import Lead

    me = make_workspace_user()
    payload = {
        "consent_basis": "customer_provided",
        "source_file": "list.csv",
        "leads": [
            {"name": "Asha Rao", "email": "asha@buyer.example", "phone": "+919400020003"},
            {"name": "Asha R", "email": "ASHA@buyer.example", "phone": "+919400020003"},
        ]
    }

    res = await client.post("/v1/api/leads/bulk-import", json=payload, headers=headers_for(me))
    assert res.status_code == 201, res.text
    assert res.json()["imported_count"] == 1
    assert res.json()["duplicates_skipped"] == 1

    db_session.expire_all()
    assert db_session.query(Lead).filter(Lead.tenant_id == me.tenant_id).count() == 1
