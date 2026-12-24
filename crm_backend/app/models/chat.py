"""
The inbox tables: conversations, the messages in them, and the merge record that says two conversations were one customer.

The merge record is the interesting one. When a workspace decides that two
numbers are the same person, the older conversation's messages move, and this is
where what happened is written down, so the move can be explained afterwards.
"""

# app/models/chat.py
from sqlalchemy import Column, Index, Integer, String, Text, DateTime, JSON, ForeignKey, func
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
from app.database import Base


class Message(Base):
    """
    Legacy Message model for raw storage of manual messages.
    Maintained for backward compatibility with non-AI message flows.
    """
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, index=True, nullable=False)

    # Unique WhatsApp Message ID (wamid)
    message_id = Column(String, unique=True, index=True)
    from_number = Column(String, index=True)
    to_number = Column(String, index=True)
    text = Column(Text, nullable=True)
    message_type = Column(String, nullable=True) # text, image, template, etc.
    payload = Column(JSON) 
    
    created_at = Column(
        DateTime(timezone=True), 
        server_default=func.now()
    )
    
    # Link to CRM Contact (Optional)
    contact_id = Column(
        Integer, 
        ForeignKey("contacts.id", ondelete="SET NULL"), 
        nullable=True
    )
    
    # Relationship using string reference
    contact = relationship("app.models.crm.Contact", back_populates="messages")


class Conversation(Base):
    """
    Represents a threaded conversation with a specific customer number.
    Used to group individual ChatMessages for the UI and AI context.
    """
    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    customer_number = Column(String, index=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # Updated whenever a new message is received; used for sorting in UI
    last_message_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    # Who in the workspace is carrying this thread. Nullable on purpose: a
    # workspace can have no one to assign to yet, and an unassigned thread is a
    # state the inbox has to show rather than an error. SET NULL on user delete,
    # so removing a person returns their threads to the unassigned list instead
    # of failing the delete or leaving a dangling id.
    assigned_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )


class ChatMessage(Base):
    """
    Represents a single normalized message in a conversation thread.
    Stores NLP metadata (intent, sentiment) and links to Vector Embeddings.
    """
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), index=True)
    
    # Stores the WhatsApp Message ID (wamid) to link status updates & embeddings
    message_id = Column(String, unique=True, index=True, nullable=True)

    from_number = Column(String)
    text = Column(Text)
    
    message_type = Column(String, default="text") 
    
    # NLP Metadata (populated by SimpleNLPService & SentimentService)
    language = Column(String, default="unknown")
    intent = Column(String, default="unclassified")
    sentiment = Column(String, default="neutral") 
    
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    # Why we are allowed to hold this message. Set to 'implied_inbound' when the
    # webhook stores it, so the conversation is auditable from its first message.
    basis = Column(String(32), nullable=True)
    basis_at = Column(DateTime(timezone=True), nullable=True)

    # The index message search reads. Declared here as well as in the migration
    # because the two are compared: an index the migrations create and the model
    # does not describe is drift, and the test that says so is right to fail.
    __table_args__ = (
        Index(
            "ix_chat_messages_text_fts",
            sql_text("to_tsvector('simple', text)"),
            postgresql_using="gin",
        ),
    )

    # --- Relationships ---
    
    # 2. Delivery Status (One-to-Many)
    statuses = relationship(
        "app.models.extensions.MessageStatus",
        back_populates="message",
        cascade="all, delete-orphan"
    )

    # 3. AI Reply Suggestions (One-to-Many)
    suggestions = relationship(
        "app.models.extensions.ReplySuggestion",
        back_populates="message",
        cascade="all, delete-orphan"
    )

    # 4. The file the customer sent with it, if there was one (One-to-One)
    media = relationship(
        "app.models.message_media.MessageMedia",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

class ConversationMerge(Base):
    """
    A record of one conversation merged into another, written by migration
    0011_merge_conversations.

    It exists for two reasons. It makes that migration reversible: downgrade
    reads these rows to put the split back, with the message ids each merge
    moved and the kept conversation's previous last_message_at. And it is the
    answer to "which thread was this message in before the merge", which is a
    question about someone's history that the current schema cannot otherwise
    answer.
    """
    __tablename__ = "conversation_merges"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, index=True, nullable=False)
    customer_number = Column(String, nullable=False)
    kept_conversation_id = Column(Integer, nullable=False)
    merged_conversation_id = Column(Integer, nullable=False)
    message_ids = Column(ARRAY(Integer), nullable=False)
    kept_last_message_at = Column(DateTime(timezone=True), nullable=True)
    merged_created_at = Column(DateTime(timezone=True), nullable=True)
    merged_last_message_at = Column(DateTime(timezone=True), nullable=True)
    merged_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
