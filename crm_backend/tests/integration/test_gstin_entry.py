# tests/integration/test_gstin_entry.py
"""
A GSTIN is refused at entry when it cannot be one.

The value prints on a tax invoice and a buyer's accountant rejects the document
a month later, so the refusal belongs at the form rather than at the printer.

Three rules, and one deliberate gap:
- the shape (2 state digits, 5 letters, 4 digits, a letter, an alphanumeric, Z,
  a check character);
- the state prefix must be a real GST state code;
- the prefix must agree with the address state when the payload carries one;
- the check character is not verified, because the research pass did not
  establish that anyone enforces it.
"""

import pytest

pytestmark = pytest.mark.asyncio


async def test_a_well_formed_gstin_is_accepted(client, make_workspace_user, headers_for):
    me = make_workspace_user()
    res = await client.post(
        "/v1/api/contacts",
        json={
            "name": "Ananya Rao",
            "gstin": "29aagcr5678n1z2",
            "billing_state_code": "29",
            "billing_address": "4 Residency Road, Bengaluru",
        },
        headers=headers_for(me),
    )
    assert res.status_code == 201, res.text
    assert res.json()["gstin"] == "29AAGCR5678N1Z2", "a lowercase GSTIN is normalised, not refused"


async def test_a_gstin_of_the_wrong_length_is_refused(client, make_workspace_user, headers_for):
    me = make_workspace_user()
    res = await client.post(
        "/v1/api/contacts",
        json={"name": "Short GSTIN", "gstin": "29AAGCR5678N1Z"},
        headers=headers_for(me),
    )
    assert res.status_code == 422, res.text
    assert "15 characters" in res.text


async def test_a_gstin_that_is_not_shaped_like_one_is_refused(
    client, make_workspace_user, headers_for
):
    me = make_workspace_user()
    res = await client.post(
        "/v1/api/contacts",
        json={"name": "Bad Shape", "gstin": "29AAGC35678N1Z2"},
        headers=headers_for(me),
    )
    assert res.status_code == 422, res.text
    assert "shaped like a GSTIN" in res.text


async def test_a_gstin_whose_state_disagrees_with_the_address_is_refused(
    client, make_workspace_user, headers_for
):
    """
    A Karnataka GSTIN on a Tamil Nadu address is one of the two being wrong.

    The document carries both, so the disagreement has to be caught here.
    """
    me = make_workspace_user()
    res = await client.post(
        "/v1/api/contacts",
        json={
            "name": "Wrong State",
            "gstin": "29AAGCR5678N1Z2",
            "billing_state_code": "33",
        },
        headers=headers_for(me),
    )
    assert res.status_code == 422, res.text
    assert "state" in res.text


async def test_an_update_is_validated_too(client, make_workspace_user, headers_for):
    """Patching is another way in, so the same rule applies to it."""
    me = make_workspace_user()
    created = await client.post(
        "/v1/api/contacts", json={"name": "Patch Me"}, headers=headers_for(me)
    )
    assert created.status_code == 201, created.text
    contact_id = created.json()["id"]

    res = await client.put(
        f"/v1/api/contacts/{contact_id}",
        json={"gstin": "not-a-gstin-at-all"},
        headers=headers_for(me),
    )
    assert res.status_code == 422, res.text
