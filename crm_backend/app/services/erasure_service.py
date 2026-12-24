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
- the personal half of any ``ai_calls`` row whose question or arguments named
  that number: the question, the arguments and the error text are cleared, and
  the row keeps its audit half

What it deliberately leaves, and why: the contact record itself, and the deals,
leads and invoices that point at it. Those are the business's records of its own
work, not the customer's messages, and deleting a contact has foreign-key
consequences across the CRM that belong to whoever runs the workspace. Say so
rather than deciding it here; ``delete_contact`` already exists for that step.

Every call writes an audit log entry with the counts, so the tenant can show the
erasure happened.

A call that removes nothing is a refusal, not a success. "Nothing was left to
erase" was a sentence that made two very different situations look the same: a
customer whose messages were already erased, and a search that looked for a
number this workspace never stored. The second is the one that matters - a
person told their data is gone when it is not - so the refusal names the number
it searched and says which of the two it was.
"""

from app.core.errors import Refusal
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.phones import normalise_phone, phone_forms
from app.models.ai_call import AiCall
from app.models.bulk import BulkJob, BulkMessage
from app.models.chat import ChatMessage, Conversation, Message
from app.models.crm import Contact
from app.models.embedding import SOURCE_CHAT_MESSAGE, Embedding
from app.models.extensions import MessageStatus, ReplySuggestion
from app.models.task import Task
from app.services import inbound_media, message_tombstones
from app.services.audit_service import AuditService


@dataclass
class ErasureResult:
    """What one erasure removed, table by table."""

    contact_id: int
    phone: Optional[str]
    #: Every spelling the search covered, so the answer can say what was looked
    #: for rather than what happened to be found.
    numbers: list = field(default_factory=list)
    messages: int = 0
    conversations: int = 0
    statuses: int = 0
    suggestions: int = 0
    embeddings: int = 0
    bulk_messages: int = 0
    legacy_messages: int = 0
    #: Tasks written from the conversations that went. They are deleted with
    #: their conversation by the foreign key, deliberately: a task to call
    #: somebody back about a conversation that no longer exists is a dead end
    #: with a name on it. Counted here so the sentence can say so.
    tasks: int = 0
    #: The files the customer sent - photos, voice notes, documents - that were
    #: actually on the volume and are now gone. Not the same as the rows: a file
    #: too large to keep had a row and no bytes, and counting it would put a
    #: number in the sentence that nobody can check.
    files: int = 0
    #: Assistant calls whose question or arguments named this customer, and whose
    #: personal half was cleared. The row is kept: it is the record of what the
    #: assistant was asked and what it answered with, and the audit half of it
    #: holds no customer. Counted so the answer can say the questions went too.
    ai_calls: int = 0

    def as_dict(self) -> dict:
        """The counts as a plain dict, for a response body or an audit row."""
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

    def _clear_assistant_questions(self, tenant_id: int, numbers: list[str]) -> int:
        """
        Clear the personal half of every assistant call that named this customer.

        The assistant panel answers questions about the workspace's own records,
        so a question about a customer carries that customer's number in the
        text the person typed and in the arguments the model asked for. Those
        two columns, and the error text, are exactly the personal half the
        retention job clears at the end of the workspace's window. An erasure
        clears them now instead of later; the row itself stays, because the
        audit half - function, outcome, row count, latency, cost - is what makes
        an answer traceable and it names no customer.

        The match is by number in every spelling the rows may hold, so a
        question about somebody else's number is not touched. A row is counted
        only when it had something to clear, which keeps the number in the
        answer one a person can check.
        """
        forms = {number for number in numbers if number}
        if not forms:
            return 0

        fragments = set()
        for number in forms:
            fragments.add(number)
            # The national form as well, because a person types the ten digits as
            # often as the same number with its country code, and the stored
            # question is what they typed.
            fragments.add(number.lstrip("+"))

        candidates = (
            self.db.query(AiCall)
            .filter(
                AiCall.tenant_id == tenant_id,
                AiCall.personal_expired_at.is_(None),
                or_(AiCall.question.isnot(None), AiCall.arguments.isnot(None)),
            )
            .all()
        )

        now = datetime.now(timezone.utc)
        cleared = 0
        for call in candidates:
            # The arguments are JSONB; the question is text. Both are searched
            # as text, because the number can be in either.
            haystack = f"{call.question or ''} {call.arguments or ''}"
            if not any(fragment in haystack for fragment in fragments):
                continue
            call.question = None
            call.arguments = None
            call.error = None
            call.personal_expired_at = now
            cleared += 1

        if cleared:
            self.db.flush()
        return cleared

    def erase_customer(
        self, tenant_id: int, contact_id: int, actor_id: Optional[int] = None
    ) -> ErasureResult:
        """
        Erase one customer's messages in this workspace, and record that it happened.

        The audit row is written here, in the same transaction as the deletion,
        because it was written by the route after this method committed - and
        nothing commits after it, so the row was rolled back and a privacy
        control that had run left no evidence it ever ran. One unit of work:
        either the erasure and its record both exist, or neither does.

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
            raise Refusal("Contact not found", status_code=404)

        if not (contact.phone or "").strip():
            # No number is not the same as no messages. The search is by number,
            # so this customer's history cannot be found at all until the number
            # they wrote in from is on the record.
            raise Refusal(
                f"{contact.name} has no phone number on their record, so there is "
                "nothing to search for. Messages are found by the number they came "
                "from: add that number to the customer and erase again.",
                status_code=409,
            )

        number = normalise_phone(contact.phone)
        # Every spelling the stored rows may hold: rows written before the door
        # canonicalised are still this customer's messages, and an erasure that
        # searches one spelling leaves the other one behind.
        numbers = sorted(phone_forms(contact.phone))

        result = ErasureResult(contact_id=contact.id, phone=number, numbers=numbers)
        message_ids = self._message_ids(tenant_id, numbers)

        if message_ids:
            # Before the messages go: the media rows are deleted by the message's
            # own cascade, so their storage keys have to be read first or the
            # files stay on the volume with nothing pointing at them.
            result.files = inbound_media.erase_for_messages(self.db, tenant_id, message_ids)

            # And the ids stay used. A customer who asks to be erased must not
            # reappear because the provider redelivered a message it never got a
            # 200 for.
            erased = (
                self.db.query(ChatMessage.message_id, ChatMessage.message_type)
                .filter(
                    ChatMessage.tenant_id == tenant_id,
                    ChatMessage.id.in_(message_ids),
                )
                .all()
            )
            message_tombstones.record(
                self.db, tenant_id, [(row[0], row[1]) for row in erased], actor_id=actor_id
            )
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
            conversation_ids = [
                row[0]
                for row in self.db.query(Conversation.id)
                .filter(
                    Conversation.tenant_id == tenant_id,
                    Conversation.customer_number.in_(numbers),
                )
                .all()
            ]
            if conversation_ids:
                # Deleted here rather than left to the foreign key, because the
                # count is part of what the person is told. The cascade would
                # remove them either way; not counting them would have the
                # answer say less than what happened.
                result.tasks = (
                    self.db.query(Task)
                    .filter(
                        Task.tenant_id == tenant_id,
                        Task.conversation_id.in_(conversation_ids),
                    )
                    .delete(synchronize_session=False)
                )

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

            result.ai_calls = self._clear_assistant_questions(tenant_id, numbers)

        removed = (
            result.messages
            + result.conversations
            + result.statuses
            + result.suggestions
            + result.embeddings
            + result.bulk_messages
            + result.legacy_messages
            + result.tasks
            + result.files
            + result.ai_calls
        )
        if removed == 0:
            # Nothing was removed, so nothing is committed: the refusal leaves
            # the workspace exactly as it was rather than writing an audit row
            # that says an erasure happened.
            self.db.rollback()
            raise Refusal(
                f"No conversations or messages in this workspace belong to {number}. "
                "Nothing was erased. If their messages came in from a different "
                "number, that is the number to search - the customer's record shows "
                f"{contact.phone}.",
                status_code=409,
            )

        AuditService(self.db).log_event(
            actor_id=actor_id,
            entity="Contact",
            entity_id=contact.id,
            action="erase_messages",
            changes={},
            meta={
                "reason": "customer erasure request",
                "phone_searched": number,
                "numbers_searched": numbers,
                "removed": result.as_dict(),
            },
            tenant_id=tenant_id,
        )

        self.db.commit()
        return result
