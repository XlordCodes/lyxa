# app/services/embedding_service.py
"""
Module: Embedding Service
Context: Pod C - Module 5 (AI RAG)

Generates vector embeddings for chat messages using the OpenAI API.
Stores vectors in PostgreSQL using pgvector for semantic search.
All operations are tenant-scoped to prevent cross-tenant data leakage.

Two embedders, one interface:

- the hosted model (``text-embedding-3-small``) when a provider key is
  configured, because it understands synonyms; and
- the local one (``northstar-local-hash-1536``) otherwise, and as the fallback
  when a provider call fails, because a deployment with no key still has to be
  able to search.

Which one produced a vector is stored on the row, so vectors from two models are
never compared: retrieval filters on the model it embedded the query with.
"""

import requests
import logging
from typing import List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import text
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from app.models.embedding import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL,
    SOURCE_ACTIVITY,
    SOURCE_CHAT_MESSAGE,
    Embedding,
)
from app.models import ChatMessage
from app.core.config import settings
from app.core.context import get_tenant_id
from app.services import local_embedding
from app.services.ai_quota import consume

logger = logging.getLogger(__name__)

# Follows AI_BASE_URL when it is set, so a local OpenAI-compatible server can
# serve embeddings too. Hard-coding the OpenAI host here is exactly the kind of
# assumption that makes "swap the model" a code change.
def _embed_url() -> str:
    base = (settings.AI_BASE_URL or "https://api.openai.com/v1").rstrip("/")
    return f"{base}/embeddings"


def provider_available() -> bool:
    """Whether the hosted embedder can be used at all."""
    return bool(settings.OPENAI_API_KEY)


def active_model() -> str:
    """The model new rows should be embedded with."""
    return EMBEDDING_MODEL if provider_available() else local_embedding.MODEL_NAME


def dims_for(model: str) -> int:
    return local_embedding.DIMS if model == local_embedding.MODEL_NAME else EMBEDDING_DIMENSIONS


def _provider_embed(text: str, tenant_id: Optional[int]) -> List[float]:
    service = EmbeddingService.__new__(EmbeddingService)
    return EmbeddingService.embed_text(service, text, tenant_id=tenant_id)


def embed_for_model(text: str, model: str, tenant_id: Optional[int] = None) -> List[float]:
    """
    Embed a query with the model its candidates were embedded with.

    Two vectors from two models are not comparable, so the caller asks for a
    model by name and gets either that model's vector or an error - never a
    vector from a different space wearing the wrong label.
    """
    if model == local_embedding.MODEL_NAME:
        return local_embedding.embed(text)
    if model == EMBEDDING_MODEL:
        if not provider_available():
            raise LookupError("the hosted embedder has no key configured")
        return _provider_embed(text, tenant_id)
    raise LookupError(f"no embedder on this deployment produces {model} vectors")


class EmbeddingService:
    def __init__(self, db: Session):
        self.db = db

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(requests.exceptions.RequestException)
    )
    def embed_text(self, text: str, tenant_id: Optional[int] = None) -> List[float]:
        """
        A vector for the text, from whichever embedder this deployment has.

        Callers that also store the vector should use ``embed_one`` and store the
        model it reports: a fallback to the local embedder means the vector is
        not from the model this method would have chosen.
        """
        if not settings.OPENAI_API_KEY:
            return local_embedding.embed(text)

        # The platform key pays for this call. Callers that know the workspace
        # pass it; the request context covers the rest.
        consume(tenant_id if tenant_id is not None else get_tenant_id())

        safe_text = text[:20000] 

        payload = {
            "model": "text-embedding-3-small",
            "input": safe_text
        }
        headers = {
            "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
            "Content-Type": "application/json"
        }

        try:
            response = requests.post(_embed_url(), json=payload, headers=headers, timeout=20)
            
            if response.status_code != 200:
                logger.error(f"OpenAI API Error: {response.text}")
                response.raise_for_status()

            data = response.json()
            
            if "data" not in data or not data["data"]:
                raise ValueError("Invalid response from OpenAI API")
            
            return data["data"][0]["embedding"]
            
        except requests.exceptions.RequestException as e:
            logger.warning(f"OpenAI API connection failed (attempting retry): {e}")
            raise

    def embed_one(self, text: str, tenant_id: Optional[int] = None) -> tuple[List[float], str, int]:
        """
        A vector and the model that produced it.

        The pair is returned together because storing one without the other is
        how a workspace ends up comparing vectors from two different spaces: the
        provider is tried first, and a provider that fails falls back to the
        local embedder, which is a different model.
        """
        model = active_model()
        try:
            return embed_for_model(text, model, tenant_id), model, dims_for(model)
        except Exception as exc:
            if model == local_embedding.MODEL_NAME:
                raise
            logger.warning("Hosted embedding failed (%s); embedding locally instead.", type(exc).__name__)
            return local_embedding.embed(text), local_embedding.MODEL_NAME, local_embedding.DIMS

    def store_embedding(self, tenant_id: int, message_id: int, vector: List[float], commit: bool = True) -> Embedding:
        """
        Save a chat message's vector, scoped to the tenant.

        One row per source: re-embedding updates in place rather than adding a
        second vector for the same message.
        """
        return self.store_source_embedding(
            tenant_id=tenant_id,
            source_type=SOURCE_CHAT_MESSAGE,
            source_id=message_id,
            vector=vector,
            commit=commit,
        )

    def store_source_embedding(
        self,
        tenant_id: int,
        source_type: str,
        source_id: int,
        vector: List[float],
        model: Optional[str] = None,
        dims: Optional[int] = None,
        commit: bool = True,
    ) -> Embedding:
        """Save any source's vector. The table is one row per (workspace, source)."""
        model = model or active_model()
        dims = dims or dims_for(model)
        existing = (
            self.db.query(Embedding)
            .filter(
                Embedding.tenant_id == tenant_id,
                Embedding.source_type == source_type,
                Embedding.source_id == source_id,
            )
            .first()
        )
        if existing:
            existing.embedding = vector
            existing.model = model
            existing.dims = dims
            emb = existing
        else:
            emb = Embedding(
                tenant_id=tenant_id,
                source_type=source_type,
                source_id=source_id,
                model=model,
                dims=dims,
                embedding=vector,
            )
            self.db.add(emb)
        if commit:
            self.db.commit()
            self.db.refresh(emb)
        return emb

    def embed_activity(self, tenant_id: int, activity_id: int, text: str, commit: bool = True) -> Embedding:
        """Embed one captured activity, so retrieval can search every channel."""
        vector, model, dims = self.embed_one(text, tenant_id=tenant_id)
        return self.store_source_embedding(
            tenant_id=tenant_id,
            source_type=SOURCE_ACTIVITY,
            source_id=activity_id,
            vector=vector,
            model=model,
            dims=dims,
            commit=commit,
        )

    def search_similar(self, tenant_id: int, vector: List[float], limit: int = 5):
        """
        Search for similar messages using Cosine Distance via pgvector.
        STRICTLY scoped to tenant to prevent cross-tenant data leakage.
        """
        sql = text("""
            SELECT source_id AS message_id, embedding <=> :vec as distance
            FROM embeddings
            WHERE tenant_id = :tenant_id AND source_type = 'chat_message' AND model = :model
            ORDER BY distance ASC
            LIMIT :limit
        """)
        
        try:
            rows = self.db.execute(
            sql,
            {"vec": str(vector), "tenant_id": tenant_id, "model": active_model(), "limit": limit},
        ).fetchall()
            return rows
        except Exception as e:
            logger.error(f"Error executing similarity search: {e}")
            raise
