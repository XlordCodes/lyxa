# tests/integration/test_ai_query_connection.py
"""
A question must not sit on a database connection while the model thinks.

The model call is the slowest part of an answer and it needs nothing from the
database. Holding the connection through it means a handful of concurrent
questions take the whole pool, and every other request in the product waits
behind a provider that may take seconds or time out.

The test watches the pool from inside the model call itself: that is the only
moment the claim is about.
"""

from types import SimpleNamespace

import pytest
from httpx import AsyncClient

from app.core.config import settings

pytestmark = pytest.mark.asyncio


class _ProbeClient:
    """A model that looks at the session while it is being waited on."""

    def __init__(self, session):
        self.session = session
        # Whether the session still held a transaction - and therefore a
        # connection - at the moment the provider was called.
        self.holding_connection: list[bool] = []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kwargs):
        self.holding_connection.append(bool(self.session.in_transaction()))
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="Nothing in the workspace matches that.", tool_calls=[]),
                    finish_reason="stop",
                )
            ]
        )


def _headers(user) -> dict:
    from app.authentication.router import create_access_token

    token = create_access_token(
        data={
            "sub": user.email,
            "id": user.id,
            "tenant_id": user.tenant_id,
            "tv": user.token_version or 0,
        }
    )
    return {"Authorization": f"Bearer {token}"}


async def test_the_connection_is_released_while_the_model_answers(
    client: AsyncClient, db_session, make_workspace_user, monkeypatch
):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-not-a-real-key")
    probe = _ProbeClient(db_session)
    monkeypatch.setattr("app.services.ai_query_service.build_client", lambda: probe)

    user = make_workspace_user(name="Owner")

    answer = await client.post(
        "/v1/api/ai/ask",
        json={"question": "how many deals do we have"},
        headers=_headers(user),
    )
    assert answer.status_code == 200, answer.text
    assert probe.holding_connection, "the model was never called"
    # The session is not in a transaction while the provider is being waited on,
    # which is the same thing as not holding a connection from the pool.
    assert probe.holding_connection == [False]
