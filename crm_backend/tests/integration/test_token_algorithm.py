# tests/integration/test_token_algorithm.py
"""
A token is accepted only if it was signed the way this service signs tokens.

Every decode names the one algorithm it will accept. Without that list a library
verifies whatever the token's own header asks for, so a token signed HS512 with
the same secret is accepted, and the classic attack - a token whose header says
"none" and which carries no signature at all - is accepted too.

The third test is the control: the same payload, signed the right way, works.
Without it the two refusals above would pass on a broken request as easily as on
a refused token.
"""

import time

import jwt
import pytest
from httpx import AsyncClient

from app.core.config import settings

pytestmark = pytest.mark.asyncio


def _payload(user) -> dict:
    return {
        "sub": user.email,
        "id": user.id,
        "tenant_id": user.tenant_id,
        "tv": user.token_version or 0,
        "exp": int(time.time()) + 600,
    }


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_a_token_signed_with_another_algorithm_is_refused(
    client: AsyncClient, make_workspace_user
):
    """
    Same secret, different algorithm: still not our token.

    If the decode accepted whatever the header named, an attacker who had the
    secret could pick the weakest algorithm available, and a signature check
    would stop meaning anything.
    """
    user = make_workspace_user(name="Owner")
    other = jwt.encode(_payload(user), settings.JWT_SECRET_KEY, algorithm="HS512")

    answer = await client.get("/v1/api/auth/users/me", headers=_bearer(other))
    assert answer.status_code == 401, answer.text


async def test_an_unsigned_token_is_refused(client: AsyncClient, make_workspace_user):
    """The 'none' algorithm is the one that removes the signature entirely."""
    user = make_workspace_user(name="Owner")
    unsigned = jwt.encode(_payload(user), key=None, algorithm="none")

    answer = await client.get("/v1/api/auth/users/me", headers=_bearer(unsigned))
    assert answer.status_code == 401, answer.text


async def test_the_same_payload_signed_the_right_way_is_accepted(
    client: AsyncClient, make_workspace_user
):
    """The control: the two refusals above are about the algorithm, not the claims."""
    user = make_workspace_user(name="Owner")
    good = jwt.encode(
        _payload(user), settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )

    answer = await client.get("/v1/api/auth/users/me", headers=_bearer(good))
    assert answer.status_code == 200, answer.text
    assert answer.json()["email"] == user.email
