# tests/integration/test_retrieval.py
"""
Search across every channel, and the backfill that makes it possible.

What has to hold: one call finds an email and a WhatsApp message in the same
answer, the ranking is by vector distance when a provider is available, the
fallback to text is labelled as such rather than dressed up as relevance, and a
workspace never sees another workspace's rows through either path.

The embedding provider is stubbed: these tests are about the query and the
scoping, not about what OpenAI would return.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import inspect, text

from app.database import Base
from app.models.activity import Activity
from app.models.chat import ChatMessage, Conversation
from app.models.crm import Contact
from app.models.embedding import SOURCE_ACTIVITY, SOURCE_CHAT_MESSAGE, Embedding
from app.services.activity_service import ActivityService
from app.services.ai_tools import run_tool
from app.services.retrieval_service import RetrievalService
from app.tasks.activity_tasks import embed_missing


def _vector(seed: float) -> list:
    """A 1536-dim vector that is close to itself and far from another seed."""
    return [seed] + [0.0] * 1535


def _workspace(db, make_workspace_user, label: str):
    user = make_workspace_user(name=label)
    contact = Contact(
        tenant_id=user.tenant_id,
        name=f"{label} Customer",
        email=f"{label.lower()}@buyer.example",
        phone=f"+9197{abs(hash(label)) % 1000000:06d}",
        owner_id=user.id,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return user, contact


def _chat(db, tenant_id, contact, body, when=None):
    convo = Conversation(tenant_id=tenant_id, customer_number=contact.phone)
    db.add(convo)
    db.commit()
    db.refresh(convo)
    message = ChatMessage(
        tenant_id=tenant_id,
        conversation_id=convo.id,
        from_number=contact.phone,
        text=body,
        message_id=f"wamid.{tenant_id}.{abs(hash(body)) % 10**9}",
        created_at=when or datetime.now(timezone.utc),
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    return message


@pytest.fixture
def stubbed_embedding(monkeypatch):
    """embed_text returns a fixed vector; the tests control the distance."""

    def _embed(self, text, tenant_id=None):
        return _vector(1.0)

    monkeypatch.setattr(
        "app.services.embedding_service.EmbeddingService.embed_text", _embed
    )
    return _embed


def test_one_search_finds_email_and_whatsapp(db_session, make_workspace_user, stubbed_embedding):
    user, contact = _workspace(db_session, make_workspace_user, "Alpha")
    activity, _ = ActivityService(db_session).capture(
        tenant_id=user.tenant_id,
        channel="email",
        body="We can start in January if the price holds.",
        contact_id=contact.id,
    )
    chat = _chat(db_session, user.tenant_id, contact, "Is the blue fabric back in stock?")

    from app.services.embedding_service import EmbeddingService

    service = EmbeddingService(db_session)
    service.store_source_embedding(user.tenant_id, SOURCE_ACTIVITY, activity.id, _vector(1.0))
    service.store_source_embedding(user.tenant_id, SOURCE_CHAT_MESSAGE, chat.id, _vector(1.0))

    result = RetrievalService(db_session).search(user.tenant_id, "when can they start")

    assert result.mode == "semantic"
    channels = {row[1] for row in result.rows}
    assert channels == {"Email", "WhatsApp"}


def test_semantic_ranking_follows_distance(db_session, make_workspace_user, stubbed_embedding):
    user, contact = _workspace(db_session, make_workspace_user, "Bravo")
    close, _ = ActivityService(db_session).capture(
        tenant_id=user.tenant_id, channel="note", body="Close to the question.", contact_id=contact.id
    )
    far, _ = ActivityService(db_session).capture(
        tenant_id=user.tenant_id, channel="note", body="Far from the question.", contact_id=contact.id
    )

    from app.services.embedding_service import EmbeddingService

    service = EmbeddingService(db_session)
    service.store_source_embedding(user.tenant_id, SOURCE_ACTIVITY, close.id, _vector(1.0))
    service.store_source_embedding(user.tenant_id, SOURCE_ACTIVITY, far.id, _vector(0.0))

    result = RetrievalService(db_session).search(user.tenant_id, "the question")

    assert result.rows[0][3].startswith("Close")


def test_without_a_provider_search_falls_back_to_text_and_says_so(
    db_session, make_workspace_user, monkeypatch
):
    user, contact = _workspace(db_session, make_workspace_user, "Charlie")
    ActivityService(db_session).capture(
        tenant_id=user.tenant_id,
        channel="email",
        body="Please confirm the delivery window for the January order.",
        contact_id=contact.id,
    )

    def _no_provider(self, text, tenant_id=None):
        raise ValueError("OPENAI_API_KEY is not configured.")

    monkeypatch.setattr(
        "app.services.embedding_service.EmbeddingService.embed_text", _no_provider
    )

    result = RetrievalService(db_session).search(user.tenant_id, "delivery window")

    assert result.mode == "text"
    assert len(result.rows) == 1
    assert "words, not meaning" in (result.note or "")

    tool_result = run_tool("search_messages", db_session, user.tenant_id, {"query": "delivery window"})
    assert tool_result.row_count == 1
    assert "Matched on words" in tool_result.summary


def test_retrieval_stays_inside_the_workspace(db_session, make_workspace_user, stubbed_embedding):
    alpha, alpha_contact = _workspace(db_session, make_workspace_user, "Delta")
    bravo, bravo_contact = _workspace(db_session, make_workspace_user, "Echo")

    from app.services.embedding_service import EmbeddingService

    service = EmbeddingService(db_session)
    alpha_row, _ = ActivityService(db_session).capture(
        tenant_id=alpha.tenant_id, channel="note", body="Alpha's private pricing note.", contact_id=alpha_contact.id
    )
    bravo_row, _ = ActivityService(db_session).capture(
        tenant_id=bravo.tenant_id, channel="note", body="Bravo's private pricing note.", contact_id=bravo_contact.id
    )
    service.store_source_embedding(alpha.tenant_id, SOURCE_ACTIVITY, alpha_row.id, _vector(1.0))
    service.store_source_embedding(bravo.tenant_id, SOURCE_ACTIVITY, bravo_row.id, _vector(1.0))

    alpha_hits = RetrievalService(db_session).search(alpha.tenant_id, "pricing note")
    bravo_hits = RetrievalService(db_session).search(bravo.tenant_id, "pricing note")

    assert [row[3] for row in alpha_hits.rows] == ["Alpha's private pricing note."]
    assert [row[3] for row in bravo_hits.rows] == ["Bravo's private pricing note."]


def test_retrieval_can_be_narrowed_to_one_customer(db_session, make_workspace_user, stubbed_embedding):
    user, contact = _workspace(db_session, make_workspace_user, "Foxtrot")
    other = Contact(tenant_id=user.tenant_id, name="Someone Else", owner_id=user.id)
    db_session.add(other)
    db_session.commit()
    db_session.refresh(other)

    from app.services.embedding_service import EmbeddingService

    service = EmbeddingService(db_session)
    mine, _ = ActivityService(db_session).capture(
        tenant_id=user.tenant_id, channel="note", body="They mentioned the deposit.", contact_id=contact.id
    )
    theirs, _ = ActivityService(db_session).capture(
        tenant_id=user.tenant_id, channel="note", body="They mentioned the deposit too.", contact_id=other.id
    )
    service.store_source_embedding(user.tenant_id, SOURCE_ACTIVITY, mine.id, _vector(1.0))
    service.store_source_embedding(user.tenant_id, SOURCE_ACTIVITY, theirs.id, _vector(1.0))

    result = RetrievalService(db_session).search(user.tenant_id, "deposit", contact_id=contact.id)

    assert [row[3] for row in result.rows] == ["They mentioned the deposit."]


# --- the table replacement -------------------------------------------------

def test_message_embeddings_is_gone_and_one_table_holds_every_source(db_session):
    inspector = inspect(db_session.get_bind())
    tables = set(inspector.get_table_names())
    assert "embeddings" in tables
    assert "message_embeddings" not in tables

    columns = {column["name"] for column in inspector.get_columns("embeddings")}
    assert {"tenant_id", "source_type", "source_id", "embedding", "model", "dims"} <= columns


def test_a_source_has_one_vector_not_two(db_session, make_workspace_user, stubbed_embedding):
    user, contact = _workspace(db_session, make_workspace_user, "Golf")
    row, _ = ActivityService(db_session).capture(
        tenant_id=user.tenant_id, channel="note", body="One note, one vector.", contact_id=contact.id
    )

    from app.services.embedding_service import EmbeddingService

    service = EmbeddingService(db_session)
    service.store_source_embedding(user.tenant_id, SOURCE_ACTIVITY, row.id, _vector(1.0))
    service.store_source_embedding(user.tenant_id, SOURCE_ACTIVITY, row.id, _vector(0.5))

    count = (
        db_session.query(Embedding)
        .filter(Embedding.tenant_id == user.tenant_id, Embedding.source_type == SOURCE_ACTIVITY)
        .count()
    )
    assert count == 1


# --- the backfill ----------------------------------------------------------

def test_the_backfill_embeds_new_sources_and_skips_embedded_ones(
    db_session, make_workspace_user, stubbed_embedding
):
    user, contact = _workspace(db_session, make_workspace_user, "Hotel")
    ActivityService(db_session).capture(
        tenant_id=user.tenant_id, channel="email", body="First captured email.", contact_id=contact.id
    )
    _chat(db_session, user.tenant_id, contact, "First captured message.")

    first = embed_missing(db_session, user.tenant_id, embed=lambda text: _vector(1.0))
    second = embed_missing(db_session, user.tenant_id, embed=lambda text: _vector(1.0))

    assert first.embedded == 2
    assert second.embedded == 0
    assert db_session.query(Embedding).filter(Embedding.tenant_id == user.tenant_id).count() == 2


def test_a_provider_failure_during_backfill_does_not_raise(db_session, make_workspace_user):
    user, contact = _workspace(db_session, make_workspace_user, "India")
    ActivityService(db_session).capture(
        tenant_id=user.tenant_id, channel="note", body="Cannot embed this today.", contact_id=contact.id
    )

    def _boom(text):
        raise RuntimeError("provider down")

    result = embed_missing(db_session, user.tenant_id, embed=_boom)
    assert result.embedded == 0
    assert result.skipped == 1


def test_one_row_that_cannot_be_embedded_does_not_stall_the_rest(
    db_session, make_workspace_user, stubbed_embedding
):
    """
    A poison row costs one row, not the workspace's backlog.

    The batch used to break on the first failure, so every row behind it in that
    workspace waited for ever - and the task returned a number that looked fine,
    which is why nobody could tell it had happened.
    """
    user, contact = _workspace(db_session, make_workspace_user, "Poison")
    for body in ("First email.", "The one that cannot embed.", "Third email."):
        ActivityService(db_session).capture(
            tenant_id=user.tenant_id, channel="email", body=body, contact_id=contact.id
        )

    def _sometimes(text):
        if "cannot embed" in text:
            raise RuntimeError("the provider refused this text")
        return _vector(1.0)

    result = embed_missing(db_session, user.tenant_id, embed=_sometimes)

    assert result.embedded == 2, "a row behind the bad one was never embedded"
    assert result.skipped == 1
    stored = (
        db_session.query(Embedding)
        .filter(Embedding.tenant_id == user.tenant_id, Embedding.source_type == SOURCE_ACTIVITY)
        .count()
    )
    assert stored == 2
