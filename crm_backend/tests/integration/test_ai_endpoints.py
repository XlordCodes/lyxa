# tests/integration/test_ai_endpoints.py
"""
An AI that is not configured has not looked at anything.

/ai/replies used to answer 200 with an empty list in that state, which reads as
"there are no suggestions for this conversation" - a claim about the
conversation that nothing checked. The old raw passthrough answered the same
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


async def test_a_provider_failure_is_an_error_not_an_empty_list(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    """
    A failed call knows nothing about the conversation.

    Returning [] made the panel say "there are no drafts to offer", which is a
    claim about the conversation that nothing checked. The route now answers 503
    with a sentence, and records the failure.
    """
    from types import SimpleNamespace

    from app.core.config import settings
    from app.models.audit import AuditLog
    from app.models.chat import ChatMessage, Conversation

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-dummy-key")

    class _Broken:
        def create(self, **kwargs):
            raise RuntimeError("provider exploded")

    monkeypatch.setattr(
        "app.services.reply_service.build_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=_Broken())),
    )
    # No RAG round trip: this test is about the failure path.
    from app.services.embedding_service import EmbeddingService

    monkeypatch.setattr(
        EmbeddingService, "embed_text", lambda self, text, tenant_id=None: [0.0] * 8
    )
    monkeypatch.setattr(EmbeddingService, "search_similar", lambda self, *a, **k: [])

    me = make_workspace_user()
    convo = Conversation(tenant_id=me.tenant_id, customer_number="+15550001234")
    db_session.add(convo)
    db_session.commit()
    db_session.refresh(convo)
    db_session.add(
        ChatMessage(
            tenant_id=me.tenant_id,
            conversation_id=convo.id,
            from_number="+15550001234",
            text="is it in stock?",
            message_id="wamid.provider-fail",
        )
    )
    db_session.commit()

    res = await client.post(f"/v1/api/ai/replies/{convo.id}", headers=headers_for(me))

    assert res.status_code == 503, res.text
    assert "could not answer" in res.json()["detail"].lower(), res.text

    db_session.expire_all()
    logged = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.tenant_id == me.tenant_id,
            AuditLog.action == "ai_replies_failed",
        )
        .first()
    )
    assert logged is not None, "a failed AI call has to leave a trace"


async def test_an_exhausted_quota_is_a_429_not_a_500(
    client: AsyncClient, db_session, make_workspace_user, headers_for, monkeypatch
):
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from app.core.config import settings
    from app.models.chat import ChatMessage, Conversation
    from app.services.ai_quota import AIQuotaExceeded
    from app.services.embedding_service import EmbeddingService

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-dummy-key")
    monkeypatch.setattr(
        "app.services.reply_service.build_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **k: None))),
    )
    monkeypatch.setattr(
        EmbeddingService, "embed_text", lambda self, text, tenant_id=None: [0.0] * 8
    )
    monkeypatch.setattr(EmbeddingService, "search_similar", lambda self, *a, **k: [])

    def _exhausted(tenant_id=None):
        raise AIQuotaExceeded(tenant_id or 1, 1, datetime.now(timezone.utc))

    monkeypatch.setattr("app.services.reply_service.consume", _exhausted)

    me = make_workspace_user()
    convo = Conversation(tenant_id=me.tenant_id, customer_number="+15550001235")
    db_session.add(convo)
    db_session.commit()
    db_session.refresh(convo)
    db_session.add(
        ChatMessage(
            tenant_id=me.tenant_id,
            conversation_id=convo.id,
            from_number="+15550001235",
            text="hello?",
            message_id="wamid.quota",
        )
    )
    db_session.commit()

    res = await client.post(f"/v1/api/ai/replies/{convo.id}", headers=headers_for(me))

    assert res.status_code == 429, res.text
    assert res.headers.get("Retry-After"), "a 429 without Retry-After leaves the caller guessing"
