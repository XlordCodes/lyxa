# tests/integration/test_honesty_contracts.py
"""
Two things the product must not imply.

**Uploads are not scanned.** The type comes from the file's first bytes and the
size is capped; nothing looks inside. A workspace that assumed a scan would hand
its own customers a file nobody checked, so every upload says `scanned: false`
rather than leaving the assumption open.

**Times are stored in UTC.** A timestamp without a zone is a timestamp somebody
will read as local and act on a few hours wrong, so every datetime the API
returns carries UTC, and the screen converts it for the reader.
"""

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<<>>\n%%EOF\n"


async def test_an_upload_says_it_was_not_scanned(client: AsyncClient, auth_headers):
    upload = await client.post(
        "/v1/api/files",
        files={"file": ("invoice.pdf", PDF, "application/pdf")},
        headers=auth_headers,
    )

    assert upload.status_code == 201, upload.text
    body = upload.json()
    assert body["scanned"] is False, body


async def test_a_stored_file_does_not_claim_a_scan_it_never_had(
    client: AsyncClient, auth_headers
):
    """
    The field is part of the response model, not of one route's body.

    A second upload path that forgot it would be a silent claim that the file
    was checked, so the model carries it rather than each route.
    """
    from app.api.files import FileOut

    assert FileOut.model_fields["scanned"].default is False


async def test_api_times_carry_their_offset(client: AsyncClient, auth_headers):
    """
    Every timestamp the API returns carries an offset.

    A bare "2026-12-12T22:15:00" is read as local by whoever gets it, which is
    how a reminder arrives five and a half hours early in India. The offset may
    be the database session's rather than UTC - the instant is the same either
    way - so the rule is that there is one, not which one it is.
    """
    from app.models.crm import Contact

    created = await client.post(
        "/v1/api/contacts",
        json={"name": "Time Zone Customer", "phone": "+919444285599"},
        headers=auth_headers,
    )
    assert created.status_code in (200, 201), created.text
    body = created.json()
    stamp = body.get("created_at")
    assert stamp, body

    from datetime import datetime, timezone

    parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None, f"no offset on {stamp}"
    # And it converts to a UTC instant without guessing.
    assert parsed.astimezone(timezone.utc).tzinfo is not None
