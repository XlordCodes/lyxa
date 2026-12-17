# tests/integration/test_a_hand_made_deal_is_in_the_trail.py
"""
A deal created by hand writes its row, inside the transaction that creates it.

DealService.create_deal committed and then called _audit, so the audit insert
landed after the commit and the request session rolled it back. A conversion's
deal had a row - that one is written by an event subscriber - and a hand-made
deal had none, so the one place somebody looks for a deal's history was empty for
every deal nobody converted.
"""

import pytest

pytestmark = pytest.mark.asyncio


async def test_a_created_deal_is_in_its_leads_trail(committing_client, fresh_session):
    from tests.integration.test_an_audit_row_survives_its_request import (
        _headers,
        _workspace_and_admin,
    )
    from app.models.crm import Lead

    client, session = committing_client
    user = _workspace_and_admin(session, 9801)
    headers = await _headers(client, user)

    lead = Lead(tenant_id=user.tenant_id, name="Hand Made", status="new", owner_id=user.id)
    session.add(lead)
    session.commit()
    session.refresh(lead)

    created = await client.post(
        "/v1/api/deals/",
        json={"lead_id": lead.id, "value_cents": 4200, "stage": "new"},
        headers=headers,
    )
    assert created.status_code in (200, 201), created.text
    deal_id = created.json()["id"]

    reader = fresh_session()
    from sqlalchemy import text

    row = reader.execute(
        text(
            "select action, changes from audit_logs where entity = 'Deal' "
            "and entity_id = :id and action = 'create'"
        ),
        {"id": deal_id},
    ).mappings().first()
    assert row is not None, "a deal created by hand wrote no Deal create row"
    assert row["changes"]["value_cents"]["new"] == 4200, row["changes"]

    timeline = await client.get(f"/v1/api/leads/{lead.id}/timeline", headers=headers)
    assert timeline.status_code == 200, timeline.text
    actions = [(r["entity"], r["action"]) for r in timeline.json()]
    assert ("Deal", "create") in actions, f"the hand-made deal is not in its lead's trail: {actions}"
