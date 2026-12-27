# tests/integration/test_modules.py
"""
Modules: a workspace that does not have deals does not have deals.

The API being closed is the point, so most of these tests call the endpoints a
disabled module owns and expect 404, not 403: the answer must not confirm that a
route exists for somebody else. The other half is the assistant, which must not
be offered a function it would then be refused.

The default matters as much as the switch: a workspace with no rows has every
module, so a business that never touched this screen keeps everything it had.
"""

import uuid

import pytest
from httpx import AsyncClient

from app.core.modules import MODULE_NAMES
from app.models.crm import Deal, Lead
from app.models.tenant import Tenant
from tests.stages import stage_id_for
from app.services.ai_tools import run_tool, tool_specs, tools_for
from app.services.module_service import (
    UnknownModule,
    enabled_modules,
    set_module,
)
from app.models.ai_call import AiCall

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# The default
# ---------------------------------------------------------------------------


async def test_a_workspace_that_never_touched_this_has_every_module(
    client: AsyncClient, auth_headers
):
    res = await client.get("/v1/api/modules", headers=auth_headers)

    assert res.status_code == 200, res.text
    body = res.json()
    assert {m["name"] for m in body["modules"]} == set(MODULE_NAMES)
    assert all(m["enabled"] for m in body["modules"])


async def test_a_new_workspace_has_every_module_enabled(db_session, make_workspace_user):
    owner = make_workspace_user()

    assert enabled_modules(db_session, owner.tenant_id) == set(MODULE_NAMES)


# ---------------------------------------------------------------------------
# Switching one off closes its API
# ---------------------------------------------------------------------------


async def test_a_disabled_module_answers_404_on_its_routes(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()

    res = await client.patch(
        "/v1/api/modules/deals", json={"enabled": False}, headers=headers_for(owner)
    )
    assert res.status_code == 200, res.text

    closed = await client.get("/v1/api/deals/", headers=headers_for(owner))
    assert closed.status_code == 404
    assert "Pipeline and deals" in closed.json()["detail"]

    # Everything else is untouched.
    assert (await client.get("/v1/api/leads/", headers=headers_for(owner))).status_code == 200
    assert (await client.get("/v1/api/contacts", headers=headers_for(owner))).status_code == 200


async def test_a_disabled_modules_export_is_closed_too(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    The export routes live in their own router, so a module gate on the deals
    router would leave the CSV open. This is that hole, closed.
    """
    owner = make_workspace_user()
    set_module(db_session, owner.tenant_id, "deals", False, owner.id)

    res = await client.get("/v1/api/deals/export", headers=headers_for(owner))

    assert res.status_code == 404


async def test_a_disabled_module_cannot_be_written_to_either(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()
    set_module(db_session, owner.tenant_id, "leads", False, owner.id)

    res = await client.post(
        "/v1/api/leads/", json={"name": "Should not exist"}, headers=headers_for(owner)
    )

    assert res.status_code == 404


async def test_switching_a_module_back_on_reopens_it(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()
    set_module(db_session, owner.tenant_id, "deals", False, owner.id)
    assert (await client.get("/v1/api/deals/", headers=headers_for(owner))).status_code == 404

    await client.patch(
        "/v1/api/modules/deals", json={"enabled": True}, headers=headers_for(owner)
    )

    assert (await client.get("/v1/api/deals/", headers=headers_for(owner))).status_code == 200


# ---------------------------------------------------------------------------
# Who may change it
# ---------------------------------------------------------------------------


async def test_a_member_cannot_switch_a_module_off(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    member = make_workspace_user(role="member")

    res = await client.patch(
        "/v1/api/modules/finance", json={"enabled": False}, headers=headers_for(member)
    )

    assert res.status_code == 403


async def test_a_viewer_can_read_the_list(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    viewer = make_workspace_user(role="viewer")

    assert (await client.get("/v1/api/modules", headers=headers_for(viewer))).status_code == 200


async def test_an_unknown_module_is_not_found(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()

    res = await client.patch(
        "/v1/api/modules/payroll", json={"enabled": False}, headers=headers_for(owner)
    )

    assert res.status_code == 404


def test_the_service_refuses_an_unknown_module(db_session, make_workspace_user):
    owner = make_workspace_user()

    with pytest.raises(UnknownModule):
        set_module(db_session, owner.tenant_id, "payroll", False, owner.id)


# ---------------------------------------------------------------------------
# Per workspace, not global
# ---------------------------------------------------------------------------


async def test_one_workspaces_choice_does_not_touch_anothers(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    retail = make_workspace_user(role="admin")
    full = make_workspace_user(role="admin")

    set_module(db_session, retail.tenant_id, "deals", False, retail.id)

    assert (await client.get("/v1/api/deals/", headers=headers_for(retail))).status_code == 404
    assert (await client.get("/v1/api/deals/", headers=headers_for(full))).status_code == 200


# ---------------------------------------------------------------------------
# The profiles
# ---------------------------------------------------------------------------


async def test_the_retail_profile_switches_off_leads_pipeline_and_deals(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()

    res = await client.post(
        "/v1/api/modules/profile", json={"profile": "retail"}, headers=headers_for(owner)
    )

    assert res.status_code == 200, res.text
    enabled = {m["name"]: m["enabled"] for m in res.json()["modules"]}
    assert enabled["leads"] is False
    assert enabled["deals"] is False
    assert enabled["inbox"] is True
    assert enabled["finance"] is True
    assert enabled["inventory"] is True

    assert (await client.get("/v1/api/leads/", headers=headers_for(owner))).status_code == 404
    assert (await client.get("/v1/api/finance/invoices", headers=headers_for(owner))).status_code == 200


async def test_the_full_profile_turns_everything_back_on(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()
    await client.post("/v1/api/modules/profile", json={"profile": "retail"}, headers=headers_for(owner))

    res = await client.post(
        "/v1/api/modules/profile", json={"profile": "full"}, headers=headers_for(owner)
    )

    assert all(m["enabled"] for m in res.json()["modules"])


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------


async def test_the_dashboard_reports_no_pipeline_in_a_workspace_without_deals(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    """
    None, not zero: zero says the pipeline is empty, which is a different claim
    from "this workspace has no pipeline".
    """
    owner = make_workspace_user()
    set_module(db_session, owner.tenant_id, "deals", False, owner.id)

    res = await client.get("/v1/api/analytics/dashboard/kpis", headers=headers_for(owner))

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total_deals"] is None
    assert body["active_deals"] is None
    assert body["total_contacts"] == 0


async def test_the_dashboard_still_counts_deals_when_the_module_is_on(
    client: AsyncClient, db_session, make_workspace_user, headers_for
):
    owner = make_workspace_user()
    lead = Lead(tenant_id=owner.tenant_id, name="A lead", owner_id=owner.id)
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)
    db_session.add(
        Deal(
            tenant_id=owner.tenant_id,
            lead_id=lead.id,
            value_cents=1000,
            stage_id=stage_id_for(db_session, owner.tenant_id, "new"),
            seller_id=owner.id,
        )
    )
    db_session.commit()

    body = (
        await client.get("/v1/api/analytics/dashboard/kpis", headers=headers_for(owner))
    ).json()

    assert body["total_deals"] == 1


# ---------------------------------------------------------------------------
# The assistant
# ---------------------------------------------------------------------------


def test_the_assistant_is_not_offered_a_module_the_workspace_lacks(
    db_session, make_workspace_user
):
    owner = make_workspace_user()
    set_module(db_session, owner.tenant_id, "deals", False, owner.id)
    set_module(db_session, owner.tenant_id, "leads", False, owner.id)

    offered = {spec["function"]["name"] for spec in tool_specs(db_session, owner.tenant_id)}

    assert "list_deals" not in offered
    assert "deals_summary" not in offered
    assert "pipeline_value" not in offered
    assert "list_leads" not in offered
    # The customer-facing half of the product is still there.
    assert {"list_contacts", "search_messages", "contact_timeline"} <= offered


def test_a_disabled_tool_is_refused_even_when_asked_for_by_name(
    db_session, make_workspace_user
):
    owner = make_workspace_user()
    set_module(db_session, owner.tenant_id, "deals", False, owner.id)

    with pytest.raises(Exception) as raised:
        run_tool("list_deals", db_session, owner.tenant_id, {})

    assert "does not have that module" in str(raised.value)


def test_a_workspace_with_everything_is_offered_every_tool(db_session, make_workspace_user):
    owner = make_workspace_user()

    names = {tool.name for tool in tools_for(db_session, owner.tenant_id)}

    assert {"list_deals", "list_leads", "list_invoices", "search_messages"} <= names
