# app/services/reply_service.py
"""
Module: AI Reply Service
Context: Pod C - AI Intelligence

Generates smart reply suggestions using RAG (Retrieval Augmented Generation).
Combines OpenAI GPT with Vector Search for context-aware answers.
All operations are tenant-scoped to prevent cross-tenant data leakage.
"""

import logging
from typing import List
from sqlalchemy.orm import Session

from app.models import ChatMessage, ReplySuggestion
from app.services.embedding_service import EmbeddingService
from app.core.ai import build_client
from app.core.config import settings
from app.services.ai_quota import consume

logger = logging.getLogger(__name__)


class AIProviderFailed(Exception):
    """
    The provider was asked and did not answer.

    Raised rather than returned as an empty list: an empty list is a claim about
    the conversation ("there is nothing to suggest"), and a failed call knows
    nothing about the conversation. The route turns this into a 503 that says so.
    """

class ReplyService:
    def __init__(self, db: Session):
        self.db = db
        self.vector_svc = EmbeddingService(db)
        self.client = build_client()

    def suggest_replies(self, tenant_id: int, conversation_id: int, top_k: int = 3) -> List[ReplySuggestion]:
        """
        Generates reply suggestions using OpenAI + Vector Search.
        All queries are scoped to tenant to prevent data leakage.
        """
        if not self.client:
            logger.error("OPENAI_API_KEY is missing. Cannot generate replies.")
            return []

        # 1. Fetch Current Context (Last 5 messages) — scoped to tenant
        msgs = (
            self.db.query(ChatMessage)
            .filter(ChatMessage.tenant_id == tenant_id,
                    ChatMessage.conversation_id == conversation_id)
            .order_by(ChatMessage.created_at.desc())
            .limit(5)
            .all()
        )
        
        if not msgs:
            return []

        # Find latest customer message for the search query
        last_customer_msg = next((m for m in msgs if m.from_number), None)
        
        # Format history (Chronological)
        history_text = "\n".join(f"User: {m.text}" if m.from_number else f"Agent: {m.text}" for m in reversed(msgs))
        
        # 2. RAG Retrieval: Search for similar past resolved cases — scoped to tenant
        knowledge_context = ""
        if last_customer_msg and last_customer_msg.text:
            try:
                query_vec = self.vector_svc.embed_text(last_customer_msg.text, tenant_id=tenant_id)
                similar_results = self.vector_svc.search_similar(tenant_id, query_vec, limit=2)
                
                if similar_results:
                    knowledge_context = "Relevant Past Responses:\n"
                    for res in similar_results:
                        msg_id = res[0]
                        past_msg = self.db.query(ChatMessage).filter(
                            ChatMessage.id == msg_id,
                            ChatMessage.tenant_id == tenant_id
                        ).first()
                        if past_msg and past_msg.text:
                            knowledge_context += f"- {past_msg.text}\n"
            except Exception as e:
                logger.warning(f"RAG lookup failed (proceeding without memory): {e}")

        # 3. Call OpenAI. Charged here, not at the top: the early returns above
        # cost nothing.
        consume(tenant_id)
        prompt = (
            f"Context:\n{history_text}\n\n"
            f"{knowledge_context}\n\n"
            f"Task: Suggest {top_k} short, professional, and helpful replies for the agent."
        )

        try:
            response = self.client.chat.completions.create(
                model=settings.AI_MODEL,
                messages=[
                    {
                        "role": "system", 
                        "content": "You are a customer support AI. Output strictly a list of replies separated by newlines. No numbering, no quotes."
                    },
                    {
                        "role": "user", 
                        "content": prompt
                    }
                ],
                temperature=0.4, 
                max_tokens=200
            )
            
            content = (response.choices[0].message.content or "").strip()

        except Exception as e:
            # The call was made and failed. Saying "no suggestions" here would be
            # a claim about the conversation that nothing checked.
            logger.error(f"AI Generation failed: {e}")
            raise AIProviderFailed(str(e)) from e

        if not content:
            # A provider that answers with nothing has not answered the question.
            raise AIProviderFailed("the provider returned an empty completion")

        # 4. Parse and Save
        lines = [line.strip().lstrip("- ").lstrip("123. ") for line in content.split("\n") if line.strip()]
        
        suggestions_objects = []
        current_msg_id = msgs[0].id 
        
        for i, text in enumerate(lines[:top_k]):
            suggestion = ReplySuggestion(
                message_id=current_msg_id,
                tenant_id=tenant_id,
                suggestion=text,
                rank=i+1
            )
            self.db.add(suggestion)
            suggestions_objects.append(suggestion)
            
        self.db.commit()
        return suggestions_objects
