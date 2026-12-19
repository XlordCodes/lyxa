# tests/integration/test_retrieval_local.py
"""
Search with no provider key at all.

This is the configuration a self-hosted install runs in, and it used to fall
back to substring matching on every search. Now it embeds locally, so what has
to hold is:

- a search with no key is ``semantic``, not text, and ranks by vector;
- the query is embedded with the model its candidates were embedded with, so a
  workspace holding rows from two models never compares them;
- a model this deployment cannot produce is skipped rather than faked, and the
  result says which path it took.
"""

from datetime import datetime, timezone

import pytest

from app.core.config import settings
from app.models.activity import Activity
from app.models.embedding import SOURCE_ACTIVITY, Embedding
from app.models.crm import Contact
from app.services import local_embedding
from app.services.activity_service import ActivityService
from app.services.retrieval_service import RetrievalService
from app.tasks.activity_tasks import embed_missing

FOREIGN_MODEL = "some-other-embedder-1536"


@pytest.fixture
def no_provider(monkeypatch):
    """A deployment with no provider key: the local embedder is all there is."""
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)


def _workspace(db, make_workspace_user, label):
    user = make_workspace_user(name=label)
    contact = Contact(tenant_id=user.tenant_id, name=f"{label} Customer", owner_id=user.id)
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return user, contact


def _capture(db, user, contact, body):
    activity, _ = ActivityService(db).capture(
        tenant_id=user.tenant_id,
        channel="email",
        body=body,
        contact_id=contact.id,
    )
    return activity


def _store(db, tenant_id, activity_id, model, text):
    db.add(
        Embedding(
            tenant_id=tenant_id,
            source_type=SOURCE_ACTIVITY,
            source_id=activity_id,
            model=model,
            dims=local_embedding.DIMS,
            embedding=local_embedding.embed(text),
        )
    )
    db.commit()


def test_search_with_no_provider_key_is_semantic_not_text(db_session, make_workspace_user, no_provider):
    user, contact = _workspace(db_session, make_workspace_user, "Local")
    invoice = _capture(db_session, user, contact, "We need the invoices corrected before we can pay.")
    _capture(db_session, user, contact, "Is the blue fabric back in stock?")

    assert embed_missing(db_session, user.tenant_id).embedded == 2

    result = RetrievalService(db_session).search(user.tenant_id, "invoice")

    assert result.mode == "semantic"
    assert local_embedding.MODEL_NAME in (result.note or "")
    assert result.rows, "a local search has to find something"
    assert "invoice" in result.rows[0][3].lower()
    assert result.rows[0][3] == invoice.body[:200]


def test_rows_embedded_by_the_active_model_are_the_ones_compared(
    db_session, make_workspace_user, no_provider
):
    """
    A row from a model this deployment cannot produce is not eligible: comparing
    it to a query embedded by another model would rank noise.
    """
    user, contact = _workspace(db_session, make_workspace_user, "Foreign")
    local_row = _capture(db_session, user, contact, "The delivery arrives on Tuesday.")
    foreign_row = _capture(db_session, user, contact, "invoice invoice invoice")

    _store(db_session, user.tenant_id, local_row.id, local_embedding.MODEL_NAME, local_row.body)
    _store(db_session, user.tenant_id, foreign_row.id, FOREIGN_MODEL, foreign_row.body)

    result = RetrievalService(db_session).search(user.tenant_id, "invoice")

    assert result.mode == "semantic"
    returned = [row[3] for row in result.rows]
    assert foreign_row.body[:200] not in returned
    assert local_row.body[:200] in returned


def test_a_workspace_with_only_foreign_vectors_says_so_and_matches_on_words(
    db_session, make_workspace_user, no_provider
):
    user, contact = _workspace(db_session, make_workspace_user, "OnlyForeign")
    activity = _capture(db_session, user, contact, "The invoice is overdue.")
    _store(db_session, user.tenant_id, activity.id, FOREIGN_MODEL, activity.body)

    result = RetrievalService(db_session).search(user.tenant_id, "invoice")

    assert result.mode == "text"
    assert result.rows
    assert "words, not meaning" in (result.note or "")


def test_switching_model_re_embeds_the_source_with_the_new_one(
    db_session, make_workspace_user, no_provider
):
    """
    One row per source, stamped with the model that made it. A change of
    embedder does not leave a workspace unsearchable: the backfill re-embeds the
    source and the row says which model it now holds. Until it reaches a source,
    that source's old vector is not eligible for a query embedded by the new
    model, so nothing is compared across spaces.
    """
    user, contact = _workspace(db_session, make_workspace_user, "Switch")
    activity = _capture(db_session, user, contact, "The invoice is overdue.")

    _store(db_session, user.tenant_id, activity.id, FOREIGN_MODEL, activity.body)

    assert embed_missing(db_session, user.tenant_id).embedded == 1

    rows = (
        db_session.query(Embedding)
        .filter(Embedding.tenant_id == user.tenant_id, Embedding.source_id == activity.id)
        .all()
    )
    assert [row.model for row in rows] == [local_embedding.MODEL_NAME]

    result = RetrievalService(db_session).search(user.tenant_id, "overdue invoice")
    assert result.mode == "semantic"


def test_the_local_embedder_is_used_for_captured_activity_without_a_key(
    db_session, make_workspace_user, no_provider
):
    user, contact = _workspace(db_session, make_workspace_user, "Stamp")
    activity = _capture(db_session, user, contact, "Priya asked for the revised proposal.")
    embed_missing(db_session, user.tenant_id)

    row = (
        db_session.query(Embedding)
        .filter(Embedding.tenant_id == user.tenant_id, Embedding.source_id == activity.id)
        .one()
    )
    assert row.model == local_embedding.MODEL_NAME
    assert row.dims == local_embedding.DIMS
    assert len(row.embedding) == local_embedding.DIMS
