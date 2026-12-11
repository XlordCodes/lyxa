# app/services/embedding_service.py
"""
Module: Embedding Service
Context: Pod C - Module 5 (AI RAG)

Generates vector embeddings for chat messages using the OpenAI API.
Stores vectors in PostgreSQL using pgvector for semantic search.
All operations are tenant-scoped to prevent cross-tenant data leakage.

ARCHITECTURAL NOTE:
- Model: text-embedding-3-small
- Dimensions: 1536 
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
from app.services.ai_quota import consume

logger = logging.getLogger(__name__)

# Follows AI_BASE_URL when it is set, so a local OpenAI-compatible server can
# serve embeddings too. Hard-coding the OpenAI host here is exactly the kind of
# assumption that makes "swap the model" a code change.
def _embed_url() -> str:
    base = (settings.AI_BASE_URL or "https://api.openai.com/v1").rstrip("/")
    return f"{base}/embeddings"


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
        Generates a vector embedding (1536 dims) for the given text using OpenAI.
        """
        if not settings.OPENAI_API_KEY:
            logger.error("OPENAI_API_KEY is not configured.")
            raise ValueError("OPENAI_API_KEY is not configured.")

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
        commit: bool = True,
    ) -> Embedding:
        """Save any source's vector. The table is one row per (workspace, source)."""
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
            existing.model = EMBEDDING_MODEL
            existing.dims = EMBEDDING_DIMENSIONS
            emb = existing
        else:
            emb = Embedding(
                tenant_id=tenant_id,
                source_type=source_type,
                source_id=source_id,
                model=EMBEDDING_MODEL,
                dims=EMBEDDING_DIMENSIONS,
                embedding=vector,
            )
            self.db.add(emb)
        if commit:
            self.db.commit()
            self.db.refresh(emb)
        return emb

    def embed_activity(self, tenant_id: int, activity_id: int, text: str, commit: bool = True) -> Embedding:
        """Embed one captured activity, so retrieval can search every channel."""
        vector = self.embed_text(text, tenant_id=tenant_id)
        return self.store_source_embedding(
            tenant_id=tenant_id,
            source_type=SOURCE_ACTIVITY,
            source_id=activity_id,
            vector=vector,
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
            WHERE tenant_id = :tenant_id AND source_type = 'chat_message'
            ORDER BY distance ASC
            LIMIT :limit
        """)
        
        try:
            rows = self.db.execute(sql, {"vec": str(vector), "tenant_id": tenant_id, "limit": limit}).fetchall()
            return rows
        except Exception as e:
            logger.error(f"Error executing similarity search: {e}")
            raise
