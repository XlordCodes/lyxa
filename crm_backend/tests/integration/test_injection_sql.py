# tests/integration/test_injection_sql.py
"""
SQL is built by SQLAlchemy, and a quote in a name is just a quote.

The audit asks whether every query is parameterized. A static check answers it
for the code that builds statements by hand; this file answers it where it
matters, by putting SQL metacharacters through the API and looking at what the
database kept.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.models.crm import Contact

pytestmark = pytest.mark.asyncio

HOSTILE = "Robert'); DROP TABLE contacts;--"


async def test_a_name_full_of_sql_is_stored_as_text(
    client: AsyncClient, auth_headers, db_session, test_user
):
    res = await client.post(
        "/v1/api/contacts",
        json={"name": HOSTILE, "email": f"sql_{uuid.uuid4().hex[:8]}@example.com"},
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text

    db_session.expire_all()
    stored = db_session.query(Contact).filter(Contact.id == res.json()["id"]).one()
    assert stored.name == HOSTILE

    # The table is still there, and still queryable.
    assert db_session.execute(text("SELECT count(*) FROM contacts")).scalar() >= 1


async def test_a_search_phrase_cannot_change_the_where_clause(
    client: AsyncClient, auth_headers, db_session, test_user, make_workspace_user
):
    mine = await client.post(
        "/v1/api/contacts",
        json={"name": "Ordinary Customer", "email": f"ord_{uuid.uuid4().hex[:8]}@example.com"},
        headers=auth_headers,
    )
    assert mine.status_code == 201, mine.text

    # A contact in another workspace, which a broken search would surface.
    other = make_workspace_user(name="Other Workspace")
    foreign = Contact(
        tenant_id=other.tenant_id,
        name="Foreign Customer",
        email=f"foreign_{uuid.uuid4().hex[:8]}@example.com",
        owner_id=other.id,
    )
    db_session.add(foreign)
    db_session.commit()

    for phrase in ("' OR 1=1 --", "%' OR '1'='1", "\\'; SELECT * FROM contacts; --"):
        res = await client.get(
            "/v1/api/contacts", params={"q": phrase, "limit": 1000}, headers=auth_headers
        )
        assert res.status_code == 200, res.text
        ids = [row["id"] for row in res.json()]
        assert foreign.id not in ids, f"{phrase!r} reached another workspace"
