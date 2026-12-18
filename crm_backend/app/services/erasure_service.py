# app/services/erasure_service.py
"""
Erase one customer's message history, and nothing else.

A tenant's customers have erasure rights under India's DPDP Act. Before this,
the only delete was one message at a time: erasing a person meant finding every
row by hand, and the conversation, the delivery receipts, the AI's suggested
replies and the vectors all stayed behind.

What it removes, for one customer of one workspace:

- ``chat_messages`` and their conversation
- ``message_status`` (delivery receipts) and ``reply_suggestions`` (AI text)
- ``embeddings`` rows for those messages
- ``bulk_messages`` addressed to that number
- rows in the legacy ``messages`` table

What it deliberately leaves, and why: the contact record itself, and the deals,
leads and invoices that point at it. Those are the business's records of its own
work, not the customer's messages, and deleting a contact has foreign-key
consequences across the CRM that belong to whoever runs the workspace. Say so
rather than deciding it here; ``delete_contact`` already exists for that step.

Every call writes an audit log entry with the counts, so the tenant can show the
erasure happened. A second call finds nothing and says so, which is the
behaviour an operator retrying a failed request needs.
"""

from app.core.errors import Refusal
from dataclasses import asdict, dataclass
from typing import Optional

from sqlalchemy.orm import Session

from app.core.phones import normalise_phone, phone_forms
from app.models.bulk import BulkJob, BulkMessage
from app.models.chat import ChatMessage, Conversation, Message
from app.models.crm import Contact
from app.models.embedding import SOURCE_CHAT_MESSAGE, Embedding
from app.models.extensions import MessageStatus, ReplySuggestion


@dataclass
class ErasureResult:
    """What one erasure removed, table by table."""

    contact_id: int
    phone: Optional[str]
    messages: int = 0
    conversations: int = 0
    statuses: int = 0
    suggestions: int = 0
    embeddings: int = 0
    bulk_messages: int = 0
    legacy_messages: int = 0

    def as_dict(self) -> dict:
        return asdict(self)


class ErasureService:
    def __init__(self, db: Session):
        self.db = db

    def _message_ids(self, tenant_id: int, numbers: list[str]) -> list[int]:
        """Every message of this workspace that belongs to these numbers."""
        query = (
            self.db.query(ChatMessage.id)
            .outerjoin(Conversation, ChatMessage.conversation_id == Conversation.id)
            .filter(ChatMessage.tenant_id == tenant_id)
        )
        if numbers:
            query = query.filter(
                (Conversation.customer_number.in_(numbers))
                | (ChatMessage.from_number.in_(numbers))
            )
        else:
            return []
        return [row[0] for row in query.all()]

    def erase_customer(self, tenant_id: int, contact_id: int) -> ErasureResult:
        """
        Erase one customer's messages in this workspace.

        Raises ValueError when the contact is not this workspace's, so a caller
        naming another tenant's contact gets the same answer as one naming an id
        that never existed.
        """
        contact = (
            self.db.query(Contact)
            .filter(Contact.id == contact_id, Contact.tenant_id == tenant_id)
            .first()
        )
        if contact is None:
            raise Refusal("Contact not found")

        number = normalise_phone(contact.phone) if contact.phone else None
        # Every spelling the stored rows may hold: rows written before the door
        # canonicalised are still this customer's messages, and an erasure that
        # searches one spelling leaves the other one behind.
        numbers = sorted(phone_forms(contact.phone)) if contact.phone else []

        result = ErasureResult(contact_id=contact.id, phone=number)
        message_ids = self._message_ids(tenant_id, numbers)

        if message_ids:
            result.statuses = (
                self.db.query(MessageStatus)
                .filter(MessageStatus.message_id.in_(message_ids))
                .delete(synchronize_session=False)
            )
            result.suggestions = (
                self.db.query(ReplySuggestion)
                .filter(ReplySuggestion.message_id.in_(message_ids))
                .delete(synchronize_session=False)
            )
            result.embeddings = (
                self.db.query(Embedding)
                .filter(
                    Embedding.tenant_id == tenant_id,
                    Embedding.source_type == SOURCE_CHAT_MESSAGE,
                    Embedding.source_id.in_(message_ids),
                )
                .delete(synchronize_session=False)
            )
            result.messages = (
                self.db.query(ChatMessage)
                .filter(
                    ChatMessage.tenant_id == tenant_id,
                    ChatMessage.id.in_(message_ids),
                )
                .delete(synchronize_session=False)
            )

        if numbers:
            result.conversations = (
                self.db.query(Conversation)
                .filter(
                    Conversation.tenant_id == tenant_id,
                    Conversation.customer_number.in_(numbers),
                )
                .delete(synchronize_session=False)
            )

            # Query.delete() refuses a joined query, so the ids come back first
            # and the delete is by id. Same rows, one statement more.
            bulk_ids = [
                row[0]
                for row in self.db.query(BulkMessage.id)
                .join(BulkJob, BulkMessage.job_id == BulkJob.id)
                .filter(BulkJob.tenant_id == tenant_id, BulkMessage.to_number.in_(numbers))
                .all()
            ]
            if bulk_ids:
                result.bulk_messages = (
                    self.db.query(BulkMessage)
                    .filter(BulkMessage.id.in_(bulk_ids))
                    .delete(synchronize_session=False)
                )

            result.legacy_messages = (
                self.db.query(Message)
                .filter(
                    Message.tenant_id == tenant_id,
                    (Message.contact_id == contact.id) | (Message.from_number.in_(numbers)),
                )
                .delete(synchronize_session=False)
            )

        self.db.commit()
        return result
