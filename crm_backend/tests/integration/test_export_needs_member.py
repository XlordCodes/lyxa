# tests/integration/test_export_needs_member.py
"""
A read-only role does not get to download the customer list.

A viewer can see records and change none of them. Handing them a CSV of every
contact defeats the role in one request, and the same is true of leads, deals and
invoices, so all four exports are checked rather than only the one that was
noticed.
"""

import pytest

pytestmark = pytest.mark.asyncio

EXPORTS = (
    "/v1/api/contacts/export",
    "/v1/api/leads/export",
    "/v1/api/deals/export",
    "/v1/api/finance/invoices/export",
)


@pytest.mark.parametrize("path", EXPORTS)
async def test_a_viewer_cannot_export(client, make_workspace_user, headers_for, path):
    viewer = make_workspace_user(role="viewer")

    refused = await client.get(path, headers=headers_for(viewer))

    assert refused.status_code == 403, f"{path} answered {refused.status_code}"


@pytest.mark.parametrize("path", EXPORTS)
async def test_a_member_can_still_export(client, make_workspace_user, headers_for, path):
    member = make_workspace_user(role="member")

    allowed = await client.get(path, headers=headers_for(member))

    assert allowed.status_code == 200, f"{path} answered {allowed.status_code}"
