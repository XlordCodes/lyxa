# app/services/chat_service.py
"""
Module: Chat Service
Context: Pod C - Module 3, 4, 5.

The central nervous system that orchestrates:
1. Message Persistence (DB)
2. NLP Tagging (Simple)
3. Dispatching AI Tasks (Celery)
4. Generic Message CRUD (for API Routers)
"""

from app.core.errors import Refusal
import logging
from typing import List, Optional
from datetime import datetime, timezone
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from app.models import Conversation, ChatMessage
from app.nlp.simple_nlp import SimpleNLPService

# Import task for async processing
from app.tasks.ai_tasks import process_message_ai
from app.core.phones import normalise_phone
from app.services import assignment
from app.services import inbound_media, message_tombstones, whatsapp_gate

logger = logging.getLogger(__name__)

class ChatService:
    def __init__(self, db: Session, nlp_service: SimpleNLPService | None = None):
        self.db = db
        self.nlp_service = nlp_service if nlp_service else SimpleNLPService()

    # --- Conversation Logic ---
    
    def upsert_conversation(self, tenant_id: int, customer_number: str) -> Conversation:
        """
        The customer's conversation, created the first time they write.
        Scoped to tenant to prevent cross-tenant conversation leaks.

        One customer, one conversation. This used to open a new one whenever
        more than 30 minutes had passed since the last message, which split a
        customer's history into a fresh thread every time they took a while to
        reply: the user's words, "he takes irregular gaps and does not want his
        threads split". The most recent row is reused when older data already
        holds more than one for the same number.

        The number is normalised first: the webhook sends bare digits and a
        client sends E.164, and comparing them raw split one customer into two
        threads.
        """
        customer_number = normalise_phone(customer_number)

        convo = self.db.query(Conversation)\
            .filter(Conversation.tenant_id == tenant_id,
                    Conversation.customer_number == customer_number)\
            .order_by(Conversation.id.desc()).first()

        if not convo:
            logger.info(f"Creating new conversation for {customer_number} (tenant={tenant_id}).")
            convo = Conversation(tenant_id=tenant_id, customer_number=customer_number)
            self.db.add(convo)
            self.db.commit()
            self.db.refresh(convo)
            # A customer writing in for the first time lands on a person rather
            # than in a shared pool nobody watches. A failure here leaves the
            # thread unassigned instead of losing the message.
            assignment.assign_new_conversation(self.db, tenant_id, convo)
        
        return convo

    def list_conversation(
        self, tenant_id: int, convo_id: int, limit: int = 50, before: Optional[int] = None
    ) -> tuple[List[ChatMessage], Optional[int]]:
        """
        One page of a conversation, newest first, scoped to the tenant.

        ``before`` is the id of the oldest message the caller already has, so the
        next page is the fifty that came before it. Ids are monotonic, so the
        cursor is exact where a created_at cursor would tie or skip when two
        messages share a second.

        Returns the rows and the cursor for the page before them, or None when
        there is nothing older.
        """
        query = (
            self.db.query(ChatMessage)
            # The file that came with a message, in the same query as the
            # messages: a thread of fifty photos would otherwise be fifty more
            # round trips to render one page.
            .options(selectinload(ChatMessage.media))
            .filter(
                ChatMessage.tenant_id == tenant_id,
                ChatMessage.conversation_id == convo_id,
            )
        )
        if before is not None:
            query = query.filter(ChatMessage.id < before)

        # One more than asked for: if it comes back, there is an older page.
        rows = query.order_by(ChatMessage.id.desc()).limit(limit + 1).all()
        has_more = len(rows) > limit
        page = rows[:limit]
        next_before = page[-1].id if has_more and page else None
        return page, next_before

    def get_conversation(self, tenant_id: int, convo_id: int) -> Conversation:
        """
        The conversation, if this workspace owns it.

        Raises ValueError when it does not, so a caller from another workspace
        gets the same answer as one naming an id that was never used.
        """
        convo = (
            self.db.query(Conversation)
            .filter(Conversation.id == convo_id, Conversation.tenant_id == tenant_id)
            .first()
        )
        if convo is None:
            raise Refusal("Conversation not found")
        return convo

    def last_inbound_at(self, tenant_id: int, customer_number: str) -> Optional[datetime]:
        """
        When this customer last messaged the workspace, or None if they never have.

        WhatsApp only allows a free-form message within 24 hours of the
        customer's own last message. That window is measured from their inbound
        message and not from our reply, so this reads the newest row that came
        from them and ignores everything the workspace sent.

        The number is normalised the same way every other lookup does it: the
        webhook stores bare digits and the UI sends E.164, and the two spellings
        of one customer must answer the same question.
        """
        if not customer_number:
            return None

        number = normalise_phone(customer_number)
        row = (
            self.db.query(ChatMessage.created_at)
            .filter(
                ChatMessage.tenant_id == tenant_id,
                ChatMessage.from_number == number,
                ChatMessage.message_type != "outgoing_text",
            )
            .order_by(ChatMessage.created_at.desc())
            .first()
        )
        return row[0] if row else None

    # --- Message Ingestion (Webhook / Manual) ---

    def _find_by_message_id(self, tenant_id: int, message_id: str):
        return (
            self.db.query(ChatMessage)
            .filter(ChatMessage.tenant_id == tenant_id, ChatMessage.message_id == message_id)
            .first()
        )

    def save_incoming(self, tenant_id: int, from_number: str, text: str, message_id: str = None, message_type: str = "text") -> Optional[ChatMessage]:
        """
        Saves incoming message and triggers the background AI pipeline.
        This is the primary entry point for Webhooks and API manual creation.
        All records are scoped to the tenant.
        """
        try:
            # One spelling of the number for the conversation, the message row
            # and every later lookup.
            from_number = normalise_phone(from_number)

            # Idempotency: Meta retries a delivery it did not get a 200 for, and
            # a retry must not create a second message or re-run the AI pipeline.
            if message_id:
                existing = self._find_by_message_id(tenant_id, message_id)
                if existing is not None:
                    logger.info(f"Duplicate delivery for {message_id}; keeping the stored message.")
                    return existing

                # A message that was deleted is not a message that never arrived.
                # The provider redelivers anything it did not get a 200 for, so
                # without this a deleted message comes back - and with it, for a
                # message that carried a file, a second copy of the file.
                if message_tombstones.is_deleted(self.db, tenant_id, message_id):
                    logger.info(
                        f"Refusing redelivery of deleted message {message_id} in workspace "
                        f"{tenant_id}; nothing is stored."
                    )
                    return None

            convo = self.upsert_conversation(tenant_id, from_number)
            
            # 1. NLP Tagging (Sync - Fast Regex)
            nlp_data = self.nlp_service.analyze_text(text) 

            # 2. Save Message
            msg = ChatMessage(
                tenant_id=tenant_id,
                conversation_id=convo.id,
                from_number=from_number,
                text=text,
                message_id=message_id,
                message_type=message_type,
                language=nlp_data.get("language", "en"),
                intent=nlp_data.get("intent", "unknown"), 
                sentiment="neutral", # Updated by Celery later
                created_at=datetime.now(timezone.utc)
            )
            
            self.db.add(msg)
            
            # Update conversation timestamp to keep it "Active"
            convo.last_message_at = datetime.now(timezone.utc)
            
            try:
                self.db.commit()
            except IntegrityError:
                # Two deliveries raced past the check above. The unique index on
                # message_id is the real guard; hand back the winner.
                self.db.rollback()
                existing = self._find_by_message_id(tenant_id, message_id)
                if existing is not None:
                    logger.info(f"Concurrent duplicate delivery for {message_id}; keeping the stored message.")
                    return existing
                raise

            self.db.refresh(msg)

            # A message that arrived is proof the number is on WhatsApp, and that
            # fact belongs on the customer record: it is what turns a "not on
            # WhatsApp" warning off again after somebody fixes the number.
            try:
                whatsapp_gate.record_whatsapp_state(
                    self.db,
                    tenant_id,
                    from_number,
                    whatsapp_gate.WHATSAPP_ON,
                    cause="An inbound message arrived from this number.",
                )
            except Exception as exc:  # never fail a saved message over a label
                logger.warning("Could not record the WhatsApp state for %s: %s", from_number, exc)
                self.db.rollback()

            # 3. Trigger Async AI Pipelines via Celery
            # Returns immediately so Webhook/API doesn't hang.
            #
            # The row is already committed at this point, so a broker that is
            # down must not undo it or report the save as failed: the message is
            # stored and only the AI pass is missing. It is logged against the
            # message id so the gap is findable, and the caller is told the truth
            # - the message was saved.
            if message_type == "text":
                try:
                    process_message_ai.delay(msg.id)
                except Exception as enqueue_error:  # broker down, queue unreachable
                    logger.error(
                        "Message %s saved, but the AI pass could not be queued: %s",
                        msg.id,
                        enqueue_error,
                    )

            return msg

        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to save incoming message from {from_number}: {e}")
            raise e

    # --- Generic Message CRUD (For Messages Router) ---
    
    def get_message(self, tenant_id: int, message_id: int) -> ChatMessage:
        """Fetch a single message by ID, scoped to tenant."""
        msg = self.db.query(ChatMessage).filter(
            ChatMessage.id == message_id,
            ChatMessage.tenant_id == tenant_id
        ).first()
        if not msg:
            raise Refusal("Message not found")
        return msg

    def list_messages(self, tenant_id: int, from_number: Optional[str] = None, message_type: Optional[str] = None, limit: int = 50) -> List[ChatMessage]:
        """
        Generic filterable list of messages, scoped to tenant.
        Used by the API to browse message history outside of a conversation context.
        """
        query = self.db.query(ChatMessage).filter(ChatMessage.tenant_id == tenant_id)
        
        if from_number:
            query = query.filter(ChatMessage.from_number == normalise_phone(from_number))
        
        if message_type:
             query = query.filter(ChatMessage.message_type == message_type)
            
        return query.order_by(ChatMessage.created_at.desc()).limit(limit).all()

    def delete_message(self, tenant_id: int, message_id: int):
        """
        Hard delete a message and the vector built from it, scoped to tenant.

        The vector had no foreign key to the message, so deleting the message
        left it behind: an orphan that search could still rank and nothing could
        reach. Deleting a row means deleting what was derived from it.
        """
        msg = self.get_message(tenant_id, message_id)

        # The file goes with the message. Deleting the row and leaving the photo
        # on the volume is a delete that deletes less than it says.
        inbound_media.erase_for_messages(self.db, tenant_id, [msg.id])

        # And the id stays used: without this a redelivery of the same message
        # finds no row, stores it again and fetches a second copy of the file.
        message_tombstones.record(
            self.db, tenant_id, [(msg.message_id, msg.message_type)]
        )

        from app.models.embedding import SOURCE_CHAT_MESSAGE, Embedding

        self.db.query(Embedding).filter(
            Embedding.tenant_id == tenant_id,
            Embedding.source_type == SOURCE_CHAT_MESSAGE,
            Embedding.source_id == msg.id,
        ).delete(synchronize_session=False)

        self.db.delete(msg)
        self.db.commit()

    def list_conversations(self, tenant_id: int, skip: int = 0, limit: int = 50) -> List[Conversation]:
        """
        Lists conversations for a specific tenant, ordered by most recent message.
        """
        return (
            self.db.query(Conversation)
            .filter(Conversation.tenant_id == tenant_id)
            .order_by(Conversation.last_message_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )
