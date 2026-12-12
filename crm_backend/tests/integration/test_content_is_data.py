# tests/integration/test_content_is_data.py
"""
Customer text comes back as data, exactly as it was stored.

The client renders it as a value, so a script tag in a contact's name is a
string that gets escaped on screen, not markup. This test holds the server half
of that: the API returns the text verbatim inside JSON, and it is the client's
job - proven separately in tests/unit/test_no_raw_html.py - never to turn it
into markup.
"""

import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

PAYLOAD = "<img src=x onerror=alert(1)>"


async def test_a_contact_name_is_returned_as_text_not_markup(
    client: AsyncClient, auth_headers
):
    created = await client.post(
        "/v1/api/contacts",
        json={"name": PAYLOAD, "email": f"xss_{uuid.uuid4().hex[:8]}@example.com"},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text

    listed = await client.get("/v1/api/contacts", params={"limit": 1000}, headers=auth_headers)
    assert listed.status_code == 200
    assert listed.headers["content-type"].startswith("application/json")

    names = [row["name"] for row in listed.json()]
    assert PAYLOAD in names, "the stored name did not come back verbatim"
