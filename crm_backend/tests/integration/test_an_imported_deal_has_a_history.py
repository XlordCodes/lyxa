"""
An imported deal arrives with a history, and a closed one says who closed it.

The deals import wrote rows straight into the table, so a deal worth 1,200 could
appear on the board with nothing in the trail: no create row, and no close row
even when the spreadsheet said it was already won. The board's own drag writes
both. A deal that came from a file should read the same as one that came from a
person.
"""

import pytest
from httpx import AsyncClient
from sqlalchemy import text

pytestmark = pytest.mark.asyncio


def _rows(*rows):
    return [dict(row) for row in rows]


def _lead(db, tenant_id, owner_id, name, email):
    from app.models.crm import Lead

    lead = Lead(tenant_id=tenant_id, name=name, email=email, owner_id=owner_id, status="new")
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead.id


async def _trail(db, deal_id):
    return db.execute(
        text(
            "SELECT action, changes FROM audit_logs WHERE entity = 'Deal' "
            "AND entity_id = :id ORDER BY id"
        ),
        {"id": deal_id},
    ).mappings().all()


async def test_an_imported_deal_leaves_a_create_row(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.models.crm import Deal

    me = make_workspace_user()
    _lead(db_session, me.tenant_id, me.id, "Asha Rao", "asha@buyer.example")

    res = await client.post(
        "/v1/api/imports/commit",
        json={
            "entity": "deals",
            "rows": _rows(
                {"Customer": "asha@buyer.example", "Value": "1,200.50", "Stage": "negotiation"}
            ),
        },
        headers=headers_for(me),
    )
    assert res.status_code == 200, res.text
    assert res.json()["created"] == 1

    db_session.expire_all()
    deal = db_session.query(Deal).filter(Deal.tenant_id == me.tenant_id).one()
    rows = await _trail(db_session, deal.id)
    actions = [row["action"] for row in rows]
    assert "create" in actions, f"an imported deal has no history: {actions}"
    create = next(row for row in rows if row["action"] == "create")
    assert create["changes"]["value_cents"]["new"] == 120050, create["changes"]
    assert create["changes"]["stage"]["new"] == "negotiation", create["changes"]
    assert create["changes"]["source"]["new"] == "import", create["changes"]


async def test_an_imported_deal_that_is_already_won_says_it_closed(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    from app.models.crm import Deal

    me = make_workspace_user()
    _lead(db_session, me.tenant_id, me.id, "Vikram Shah", "vikram@buyer.example")

    res = await client.post(
        "/v1/api/imports/commit",
        json={
            "entity": "deals",
            "rows": _rows({"Customer": "vikram@buyer.example", "Value": "900", "Stage": "won"}),
        },
        headers=headers_for(me),
    )
    assert res.json()["created"] == 1, res.text

    db_session.expire_all()
    deal = db_session.query(Deal).filter(Deal.tenant_id == me.tenant_id).one()
    rows = await _trail(db_session, deal.id)
    actions = [row["action"] for row in rows]
    assert "close" in actions, f"a deal imported as won never closed: {actions}"
    close = next(row for row in rows if row["action"] == "close")
    # The row arrived already won: it was never in "new", so the close row says it
    # closed out of the stage it was created in. The old value used to be the word
    # "new" whatever the file said, which described a journey the deal never made.
    assert close["changes"]["stage"] == {"old": "won", "new": "won"}, close["changes"]
    assert close["changes"]["value_cents"]["new"] == 90000, close["changes"]
