# app/tasks/ai_tasks.py
"""
Module: AI Background Tasks
Context: Pod C - Async Intelligence

Pipeline:
1. Sentiment Analysis (OpenAI GPT)
2. Vector Embedding (OpenAI API)

This task is triggered asynchronously after a new ChatMessage is saved.
"""

import logging

from celery.exceptions import Retry

from app.core.celery_app import celery_app
from app.database import worker_session
from app.models.chat import ChatMessage
from app.services.sentiment_service import SentimentService
from app.services.embedding_service import EmbeddingService

logger = logging.getLogger(__name__)


@celery_app.task(name="process_message_ai", bind=True, max_retries=3)
def process_message_ai(self, message_id: int):
    """
    Background task to enrich a message with AI metadata.
    """
    db = worker_session()
    # What happened, as a value rather than only as a log line. An enrichment
    # that failed leaves the column empty, and empty looks exactly like "not
    # processed yet", so the outcome has to be reported somewhere a person reads.
    outcome = {"message_id": message_id, "sentiment": "skipped", "embedding": "skipped"}
    try:
        # 1. Fetch Message
        msg = db.query(ChatMessage).filter(ChatMessage.id == message_id).first()
        if not msg:
            logger.warning(f"AI Task: Message {message_id} not found.")
            return {**outcome, "status": "not_found"}

        # Skip empty messages (e.g., image-only)
        if not msg.text or not msg.text.strip():
            logger.info(f"AI Task: Msg {message_id} is empty. Skipping AI.")
            return {**outcome, "status": "empty"}

        # --- 2. Sentiment Analysis (OpenAI) ---
        try:
            sentiment_svc = SentimentService(db)
            detected_sentiment = sentiment_svc.analyze_and_store(msg.id)
            outcome["sentiment"] = "stored"
            logger.info(f"AI Task: Msg {msg.id} sentiment -> {detected_sentiment}")
        except Exception as e:
            outcome["sentiment"] = "failed"
            logger.error(f"AI Task: Sentiment failed for msg {msg.id}: {e}")

        # --- 3. Vector Embedding (OpenAI) ---
        try:
            embed_svc = EmbeddingService(db)

            # Generate Vector, and the model that made it, so the row says
            # which space it is in.
            vector, model, dims = embed_svc.embed_one(msg.text, tenant_id=msg.tenant_id)

            # Store in pgvector column
            embed_svc.store_source_embedding(
                tenant_id=msg.tenant_id,
                source_type="chat_message",
                source_id=msg.id,
                vector=vector,
                model=model,
                dims=dims,
            )
            outcome["embedding"] = "stored"
            logger.info(f"AI Task: Msg {msg.id} embedded successfully.")

        except Exception as e:
            outcome["embedding"] = "retrying"
            logger.error(f"AI Task: Embedding failed for msg {msg.id}: {e}")
            # Retry on network/API errors
            raise self.retry(exc=e, countdown=10)

        return {**outcome, "status": "done"}

    except Retry:
        # A retry is the task asking to run again, not a failure of the task.
        # Catching it with the broad handler below is how the embedding path
        # asked for a retry and then reported a critical failure instead.
        raise
    except Exception as e:
        outcome["status"] = "crashed"
        logger.error(f"AI Task: Critical Failure on msg {message_id}: {e}")
        return outcome
    finally:
        db.close()