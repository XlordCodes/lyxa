# tests/integration/test_ai_endpoints.py
"""
An AI that is not configured has not looked at anything.

/ai/replies used to answer 200 with an empty list in that state, which reads as
"there are no suggestions for this conversation" - a claim about the
conversation that nothing checked. /ai/generate already answered the same
situation with a 503 and a sentence saying why.
"""

import pytest
from httpx import AsyncClient

from app.models.chat import ChatMessage, Conversation

pytestmark = pytest.mark.asyncio


async def test_reply_suggestions_say_the_ai_is_not_configured(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")

    me = make_workspace_user()
    convo = Conversation(tenant_id=me.tenant_id, customer_number="+15550009999")
    db_session.add(convo)
    db_session.commit()
    db_session.refresh(convo)
    db_session.add(
        ChatMessage(
            tenant_id=me.tenant_id,
            conversation_id=convo.id,
            from_number="+15550009999",
            text="do you have this in blue?",
            message_id="wamid.ai-probe",
        )
    )
    db_session.commit()

    res = await client.post(f"/v1/api/ai/replies/{convo.id}", headers=headers_for(me))

    assert res.status_code == 503, res.text
    assert "not configured" in res.json()["detail"].lower(), res.text
