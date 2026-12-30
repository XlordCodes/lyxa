# app/models/__init__.py
"""
Module: Model Registry
Context: Core Architecture

Exports all models so Alembic can detect them for migrations.
This file is the Single Source of Truth for the DB schema.
"""

# 1. Base
from app.database import Base

# 2. Auth & Core
from .tenant import Tenant
from .auth import User, Role, SignupChallenge
from .platform import PlatformAccessLog, PlatformOwner, PlatformSupportSession

# 3. Audit & Activity (Pod B Module 3)
from .audit import AuditLog, ActivityFeed
from .ai_call import AiCall
from .activity import Activity
from .ingest_key import IngestKey

# 4. CRM & Communication (Pod A & Pod B Module 1)
from .crm import Contact, Lead, Deal
from .chat import Message, Conversation, ChatMessage, ConversationMerge
from .message_media import MessageMedia
from .message_tombstone import MessageTombstone
from .followup import FollowupDismissal
from .saved_reply import SavedReply
from .consent import ConsentEvent

# 4b. BYON: Email Templates (Pod C - Phase 17)
from .email_template import EmailTemplate
from .whatsapp_template import WhatsAppTemplate
from .workspace_module import WorkspaceModule
from .idempotency import IdempotencyKey
from .invite import Invite
from .export_job import ExportJob
from .notification import Notification
from .password_reset import PasswordReset
from .stored_file import StoredFile
from .segment import Segment
from .task import Task
from .bulk import BulkJob, BulkMessage, EmailQueue

# 5. Extensions
from .extensions import MessageStatus, ReplySuggestion
from .embedding import Embedding

# 6. Finance (Pod B Module 2)
from .finance import Invoice, InvoiceItem, Payment, LedgerEntry

# 7. Inventory (Pod B Module 5)
from .inventory import Product, StockTransaction

# Export for Alembic
__all__ = [
    "Base",
    "User", "Role", "Tenant", "AiCall", "Activity", "IngestKey", 
    "AuditLog", "ActivityFeed",
    "Contact", "Lead", "Deal",
    "Message", "Conversation", "ChatMessage", "MessageMedia", "MessageTombstone",
    "BulkJob", "BulkMessage", "EmailQueue",
    "MessageStatus", "Embedding", "ReplySuggestion",
    "Invoice", "InvoiceItem", "Payment", "LedgerEntry",
    "Product", "StockTransaction",
    "EmailTemplate",
    "WhatsAppTemplate",
    "WorkspaceModule",
    "Segment",
    "IdempotencyKey",
    "Invite",
    "PasswordReset",
    "StoredFile",
    "DealAttachment",
    "LeadCaptureForm",
]
from app.models.lead_provenance import LeadProvenance  # noqa: F401
from app.models.dunning import InvoiceReminder  # noqa: E402,F401
from app.models.company import Company, ContactCompany  # noqa: E402,F401
from app.models.session import UserSession  # noqa: E402,F401
from app.models.quote import Quote, QuoteItem  # noqa: E402,F401
from app.models.deal_attachment import DealAttachment  # noqa: E402,F401
from app.models.lead_capture_form import LeadCaptureForm  # noqa: E402,F401
from app.models.recurring import (  # noqa: E402,F401
    InvoiceSchedule,
    InvoiceScheduleItem,
    InvoiceScheduleRun,
)
from app.models.mfa import MfaRecoveryCode  # noqa: E402,F401
from app.models.saved_view import SavedView  # noqa: E402,F401
from app.models.automation import Automation, AutomationRun  # noqa: E402,F401
from app.models.page_view import PageView  # noqa: E402,F401
