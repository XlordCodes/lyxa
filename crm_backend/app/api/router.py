# app/api/router.py
"""
Module: Central API Router
Context: Core Architecture.

Aggregates all domain-specific routers into a single 'api_router'.
This keeps main.py clean and centralizes URL prefix management.
"""

from fastapi import APIRouter, Depends

# --- Import Domain Routers ---

# 1. Auth & Core
from app.authentication.router import router as auth_router
from app.api.password_reset import router as password_reset_router
from app.api.roles import router as roles_router
from app.api.tenants import router as tenants_router

# 2. Integrations (Pod C)
from app.api.emailer import router as emailer_router
from app.api.whatsapp import router as whatsapp_router
from app.api.webhooks import router as webhooks_router
from app.api.bulk import router as bulk_router
from app.api.exports import router as exports_router
from app.api.followup import router as followup_router

# 3. CRM Data (Pod A/B)
from app.api.contacts import router as contacts_router
from app.api.capture import router as capture_router
from app.api.evidence import router as evidence_router
from app.api.imports import router as imports_router
from app.api.sessions import router as sessions_router
from app.api.billing import router as billing_router
from app.api.messages import router as messages_router
from app.api.deals import router as deals_router
from app.api.reports import router as reports_router
from app.api.platform import router as platform_router
from app.api.sequences import router as sequences_router
from app.api.portal import router as portal_router
from app.api.sales_targets import router as sales_targets_router
from app.api.deal_stages import router as deal_stages_router

# 4. Finance (Pod B)
from app.api.finance import router as finance_router
from app.api.dunning import router as dunning_router
from app.api.companies import router as companies_router
from app.api.quotes import router as quotes_router
from app.api.leads import router as leads_router
from app.api.legal import router as legal_router

# 5. AI & Intelligence (Pod C)
from app.api.vector import router as vector_router
from app.api.chat import router as chat_router
from app.api.inbox_assign import router as inbox_assign_router
from app.api.inbox_search import router as inbox_search_router
from app.api.custom_fields import router as custom_fields_router
from app.api.price_book import router as price_book_router
from app.api.record_attachments import router as record_attachments_router
from app.api.tags import router as tags_router
from app.api.mailboxes import router as mailboxes_router
from app.api.saved_replies import router as saved_replies_router
from app.api.tasks import router as tasks_router
from app.api.receivables import router as receivables_router
from app.api.replies import router as replies_router
from app.api.ai_query import router as ai_query_router
from app.api.activities import router as activities_router
from app.api.ingest import router as ingest_router

# 6. Operations & Analytics
from app.api.status import router as status_router
from app.api.notifications import router as notifications_router
from app.api.analytics import router as analytics_router
from app.api.audit import router as audit_router

# 7. Inventory 
from app.api.inventory import router as inventory_router

# 8. Privacy (erasure)
from app.api.privacy import router as privacy_router

# 9. Campaigns: segments, campaigns, and the public unsubscribe link
from app.api.campaigns import router as campaigns_router
from app.api.files import router as files_router
from app.api.unsubscribe import router as unsubscribe_router
from app.api.pay import router as pay_router
from app.api.payments import router as payments_router
from app.api.recurring import router as recurring_router

# 10. Modules (which parts of the product this workspace uses)
from app.api.modules import router as modules_router
from app.api.saved_views import router as saved_views_router
from app.api.automations import router as automations_router
from app.core.module_gate import require_module

# --- Initialize Central Router ---
api_router = APIRouter()

# --- Register Routes ---

# Authentication & Identity
api_router.include_router(auth_router, prefix="/auth", tags=["Authentication"])
api_router.include_router(password_reset_router)
api_router.include_router(roles_router, prefix="/roles", tags=["Roles"])
api_router.include_router(tenants_router, tags=["Tenants"])

# Integrations
api_router.include_router(emailer_router, prefix="/email", tags=["Emailer"])
api_router.include_router(whatsapp_router, tags=["WhatsApp"], dependencies=[Depends(require_module("inbox"))]) 
api_router.include_router(webhooks_router, tags=["Webhooks"]) 
api_router.include_router(
    bulk_router, prefix="/bulk", tags=["Bulk Messaging"], dependencies=[Depends(require_module("campaigns"))]
)

# Exports. Registered before the list routers they mirror: each export path
# (/contacts/export, /leads/export, /finance/invoices/export) would otherwise be
# read as a record id by the neighbouring detail route.
api_router.include_router(exports_router, tags=["Exports"])

# CRM
api_router.include_router(contacts_router, tags=["Contacts"]) 
api_router.include_router(tags_router, tags=["Tags"])
api_router.include_router(imports_router, prefix="/imports", tags=["Imports"])
api_router.include_router(capture_router, tags=["Lead capture"])
api_router.include_router(evidence_router, tags=["Evidence"])
api_router.include_router(sessions_router, prefix="/auth", tags=["Sessions"])
api_router.include_router(billing_router, prefix="/billing", tags=["Billing"])
api_router.include_router(messages_router, tags=["Messages"], dependencies=[Depends(require_module("inbox"))]) 
api_router.include_router(
    leads_router, prefix="/leads", tags=["Leads"], dependencies=[Depends(require_module("leads"))]
)
api_router.include_router(legal_router, prefix="/legal", tags=["Legal"])
# The portal: two member routes that hand out and cancel a link, and one public
# page the customer opens. The page is public by design - the token is the
# credential - so it is included without a module or login dependency, the way
# the pay page is.
api_router.include_router(portal_router, tags=["Customer portal"])
api_router.include_router(
    sequences_router, tags=["Sequences"], dependencies=[Depends(require_module("deals"))]
)
api_router.include_router(reports_router, tags=["Reports"])
api_router.include_router(platform_router, prefix="/platform", tags=["Platform"])
api_router.include_router(
    deals_router, prefix="/deals", tags=["Deals"], dependencies=[Depends(require_module("deals"))]
)
# Targets are read wherever deals are: the number a rep is measured against sits
# beside the pipeline it is measured from.
api_router.include_router(
    sales_targets_router,
    prefix="/sales",
    tags=["Sales targets"],
    dependencies=[Depends(require_module("deals"))],
)
api_router.include_router(
    deal_stages_router,
    prefix="/stages",
    tags=["Deal stages"],
    dependencies=[Depends(require_module("deals"))],
)

# Finance
api_router.include_router(
    finance_router, prefix="/finance", tags=["Finance"], dependencies=[Depends(require_module("finance"))]
)

# Inventory
api_router.include_router(privacy_router, prefix="/privacy", tags=["Privacy"])
api_router.include_router(
    inventory_router, prefix="/inventory", tags=["Inventory"], dependencies=[Depends(require_module("inventory"))]
)

# AI
api_router.include_router(
    vector_router, prefix="/vector", tags=["AI/Vector"], dependencies=[Depends(require_module("inbox"))]
) 

api_router.include_router(
    chat_router, prefix="/chat", tags=["Chat/NLP"], dependencies=[Depends(require_module("inbox"))]
) 

api_router.include_router(
    replies_router, prefix="/ai", tags=["AI/Replies"], dependencies=[Depends(require_module("inbox"))]
) 
api_router.include_router(ai_query_router, prefix="/ai", tags=["AI Query"])
api_router.include_router(
    activities_router, prefix="/activities", tags=["Activity Capture"], dependencies=[Depends(require_module("activity"))]
)
api_router.include_router(ingest_router, tags=["Ingest"])
api_router.include_router(notifications_router)

# Ops & Analytics
api_router.include_router(status_router, prefix="/status", tags=["Reliability"]) 
api_router.include_router(analytics_router, prefix="/analytics", tags=["Analytics"]) 
api_router.include_router(audit_router, prefix="/audit", tags=["Audit"])

# Campaigns: the builder and its report. The old /bulk routes stay where they
# are; these are the ones the screen uses.
api_router.include_router(
    campaigns_router, tags=["Campaigns"], dependencies=[Depends(require_module("campaigns"))]
)

# 10. Files: the documents a workspace carries (an externally issued invoice,
# a purchase order, a signed note). Not module-gated: every workspace has them.
api_router.include_router(files_router, tags=["Files"])
api_router.include_router(followup_router, prefix="/inbox", tags=["Inbox"])
api_router.include_router(inbox_assign_router, prefix="/inbox", tags=["Inbox"])
api_router.include_router(inbox_search_router, prefix="/inbox", tags=["Inbox"])
api_router.include_router(
    saved_replies_router, prefix="/saved-replies", tags=["Inbox"], dependencies=[Depends(require_module("inbox"))]
)
api_router.include_router(
    mailboxes_router, prefix="/mailboxes", tags=["Inbox"], dependencies=[Depends(require_module("inbox"))]
)
api_router.include_router(custom_fields_router, prefix="/custom-fields", tags=["Custom fields"])
api_router.include_router(price_book_router, prefix="/price-book", tags=["Price book"])
api_router.include_router(record_attachments_router, tags=["Attachments"])
api_router.include_router(
    receivables_router, prefix="/finance", tags=["Finance"], dependencies=[Depends(require_module("finance"))]
)
api_router.include_router(
    dunning_router, prefix="/finance", tags=["Finance"], dependencies=[Depends(require_module("finance"))]
)
api_router.include_router(companies_router, tags=["Companies"])
api_router.include_router(quotes_router, tags=["Quotes"])

# Tasks hang off contacts, deals, leads and threads, which live in different
# modules, so they are not gated on one: a workspace with only contacts still
# needs to be reminded to call somebody.
api_router.include_router(tasks_router, prefix="/tasks", tags=["Tasks"])

# The unsubscribe link is public on purpose: the person clicking it is a
# customer, not a user, and the signed token is what protects it.
api_router.include_router(unsubscribe_router, tags=["Unsubscribe"])
# The pay link is public for the same reason the unsubscribe link is: the person
# opening it is a customer with an invoice, not a user of this product.
api_router.include_router(pay_router, tags=["Pay"])
api_router.include_router(payments_router, tags=["Payments"])
api_router.include_router(recurring_router, tags=["Recurring invoices"])

# Modules: always available, whatever the workspace has switched off.
api_router.include_router(modules_router, tags=["Modules"])

# Saved views: the filters a person uses more than once, named. Not a segment:
# a segment is who a campaign may message, a view is what a list is showing.
api_router.include_router(saved_views_router, tags=["Saved views"])

# Trigger, wait, send. Rules a workspace writes; the send asks consent at the
# moment it sends rather than when the rule was written.
api_router.include_router(automations_router, tags=["Automations"])