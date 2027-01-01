# Role matrix

Generated from the route table by tests/integration/test_role_matrix.py.
Do not edit by hand: a new route makes this file stale and the test fails.

| Method | Route | Declared roles |
| --- | --- | --- |
| DELETE | `/v1/api/auth/sessions/{session_id}` | any authenticated role |
| DELETE | `/v1/api/auth/users/invites/{invite_id}` | admin |
| DELETE | `/v1/api/auth/users/{user_id}` | admin |
| DELETE | `/v1/api/automations/{automation_id}` | admin, member |
| DELETE | `/v1/api/companies/{company_id}/attachments/{file_id}` | admin, member |
| DELETE | `/v1/api/companies/{company_id}/contacts/{contact_id}` | admin, member |
| DELETE | `/v1/api/contacts/{contact_id}` | admin, member |
| DELETE | `/v1/api/contacts/{contact_id}/attachments/{file_id}` | admin, member |
| DELETE | `/v1/api/contacts/{contact_id}/tags/{tag_id}` | admin, member |
| DELETE | `/v1/api/custom-fields/{definition_id}` | admin, member |
| DELETE | `/v1/api/deals/{deal_id}` | admin, member |
| DELETE | `/v1/api/deals/{deal_id}/attachments/{file_id}` | admin, member |
| DELETE | `/v1/api/deals/{deal_id}/tags/{tag_id}` | admin, member |
| DELETE | `/v1/api/finance/invoices/{invoice_id}` | admin, member |
| DELETE | `/v1/api/finance/payments-provider` | admin, member |
| DELETE | `/v1/api/finance/recurring-invoices/{schedule_id}` | admin, member |
| DELETE | `/v1/api/ingest-keys/{key_id}` | admin |
| DELETE | `/v1/api/mailboxes/{mailbox_id}` | admin |
| DELETE | `/v1/api/messages/{message_id}` | admin, member |
| DELETE | `/v1/api/price-book/{item_id}` | admin, member |
| DELETE | `/v1/api/privacy/customers/{contact_id}` | admin |
| DELETE | `/v1/api/quotes/{quote_id}` | admin, member |
| DELETE | `/v1/api/reports/{report_id}` | admin, member |
| DELETE | `/v1/api/sales/targets/{target_id}` | admin, member |
| DELETE | `/v1/api/saved-replies/{saved_reply_id}` | admin, member |
| DELETE | `/v1/api/saved-views/{view_id}` | admin, member |
| DELETE | `/v1/api/segments/{segment_id}` | admin, member |
| DELETE | `/v1/api/stages/{stage_id}` | admin |
| DELETE | `/v1/api/tags/{tag_id}` | admin, member |
| GET | `/v1/api/activities` | any authenticated role |
| GET | `/v1/api/analytics/avg-response` | any authenticated role |
| GET | `/v1/api/analytics/dashboard/kpis` | any authenticated role |
| GET | `/v1/api/analytics/kpis` | any authenticated role |
| GET | `/v1/api/analytics/sales-summary` | any authenticated role |
| GET | `/v1/api/analytics/sentiment` | any authenticated role |
| GET | `/v1/api/audit/activity` | any authenticated role |
| GET | `/v1/api/audit/logs` | admin |
| GET | `/v1/api/auth/mfa/status` | any authenticated role |
| GET | `/v1/api/auth/roles` | admin |
| GET | `/v1/api/auth/sessions` | any authenticated role |
| GET | `/v1/api/auth/tenant/users` | admin |
| GET | `/v1/api/auth/users/invites` | admin |
| GET | `/v1/api/auth/users/me` | any authenticated role |
| GET | `/v1/api/automations` | any authenticated role |
| GET | `/v1/api/automations/fields` | any authenticated role |
| GET | `/v1/api/automations/{automation_id}/runs` | any authenticated role |
| GET | `/v1/api/billing` | any authenticated role |
| GET | `/v1/api/bulk/jobs` | any authenticated role |
| GET | `/v1/api/bulk/jobs/{job_id}` | any authenticated role |
| GET | `/v1/api/bulk/quota` | any authenticated role |
| GET | `/v1/api/campaigns` | any authenticated role |
| GET | `/v1/api/campaigns/{campaign_id}` | any authenticated role |
| GET | `/v1/api/capture/form` | admin, member |
| GET | `/v1/api/chat/conversations` | any authenticated role |
| GET | `/v1/api/chat/conversations/{cid}` | any authenticated role |
| GET | `/v1/api/chat/media/{media_id}` | any authenticated role |
| GET | `/v1/api/chat/media/{media_id}/state` | any authenticated role |
| GET | `/v1/api/companies` | any authenticated role |
| GET | `/v1/api/companies/duplicates` | any authenticated role |
| GET | `/v1/api/companies/{company_id}` | any authenticated role |
| GET | `/v1/api/companies/{company_id}/attachments` | any authenticated role |
| GET | `/v1/api/contacts` | any authenticated role |
| GET | `/v1/api/contacts/duplicates` | any authenticated role |
| GET | `/v1/api/contacts/export` | admin, member |
| GET | `/v1/api/contacts/{contact_id}` | any authenticated role |
| GET | `/v1/api/contacts/{contact_id}/attachments` | any authenticated role |
| GET | `/v1/api/contacts/{contact_id}/companies` | any authenticated role |
| GET | `/v1/api/contacts/{contact_id}/consent` | admin, member |
| GET | `/v1/api/contacts/{contact_id}/portal-link` | admin, member |
| GET | `/v1/api/contacts/{contact_id}/tags` | any authenticated role |
| GET | `/v1/api/custom-fields` | any authenticated role |
| GET | `/v1/api/deals/` | any authenticated role |
| GET | `/v1/api/deals/export` | admin, member |
| GET | `/v1/api/deals/{deal_id}/attachments` | any authenticated role |
| GET | `/v1/api/deals/{deal_id}/attachments/{file_id}` | any authenticated role |
| GET | `/v1/api/deals/{deal_id}/notes` | any authenticated role |
| GET | `/v1/api/deals/{deal_id}/tags` | any authenticated role |
| GET | `/v1/api/email/queue/{job_id}` | admin, member |
| GET | `/v1/api/evidence/leads/{lead_id}/pages` | any authenticated role |
| GET | `/v1/api/evidence/who-opened` | any authenticated role |
| GET | `/v1/api/exports/jobs/{job_id}` | any authenticated role |
| GET | `/v1/api/exports/jobs/{job_id}/download` | any authenticated role |
| GET | `/v1/api/files/{file_id}` | any authenticated role |
| GET | `/v1/api/finance/dunning` | admin, member |
| GET | `/v1/api/finance/gst/summary` | admin, member |
| GET | `/v1/api/finance/gst/supplier` | admin, member |
| GET | `/v1/api/finance/invoices` | any authenticated role |
| GET | `/v1/api/finance/invoices/export` | admin, member |
| GET | `/v1/api/finance/invoices/{invoice_id}` | any authenticated role |
| GET | `/v1/api/finance/invoices/{invoice_id}/history` | any authenticated role |
| GET | `/v1/api/finance/invoices/{invoice_id}/pay-link` | admin, member |
| GET | `/v1/api/finance/payments-provider` | admin, member |
| GET | `/v1/api/finance/receivables` | admin, member |
| GET | `/v1/api/finance/recurring-invoices` | admin, member |
| GET | `/v1/api/finance/recurring-invoices/{schedule_id}` | admin, member |
| GET | `/v1/api/inbox/assignees` | any authenticated role |
| GET | `/v1/api/inbox/conversations` | any authenticated role |
| GET | `/v1/api/inbox/conversations/{cid}/invoices` | admin, member |
| GET | `/v1/api/inbox/followups` | any authenticated role |
| GET | `/v1/api/inbox/search` | any authenticated role |
| GET | `/v1/api/ingest-keys` | admin |
| GET | `/v1/api/inventory/products` | any authenticated role |
| GET | `/v1/api/inventory/products/{product_id}` | any authenticated role |
| GET | `/v1/api/leads/` | any authenticated role |
| GET | `/v1/api/leads/export` | admin, member |
| GET | `/v1/api/leads/{lead_id}` | any authenticated role |
| GET | `/v1/api/leads/{lead_id}/timeline` | any authenticated role |
| GET | `/v1/api/legal/acceptances` | any authenticated role |
| GET | `/v1/api/mailboxes` | any authenticated role |
| GET | `/v1/api/messages` | any authenticated role |
| GET | `/v1/api/messages/{message_id}` | any authenticated role |
| GET | `/v1/api/modules` | any authenticated role |
| GET | `/v1/api/notifications` | any authenticated role |
| GET | `/v1/api/price-book` | any authenticated role |
| GET | `/v1/api/quotes` | any authenticated role |
| GET | `/v1/api/quotes/{quote_id}` | any authenticated role |
| GET | `/v1/api/reports` | any authenticated role |
| GET | `/v1/api/reports/datasets` | any authenticated role |
| GET | `/v1/api/reports/{report_id}/export` | any authenticated role |
| GET | `/v1/api/reports/{report_id}/rows` | any authenticated role |
| GET | `/v1/api/roles/` | admin |
| GET | `/v1/api/sales/targets` | admin, member |
| GET | `/v1/api/sales/targets/progress` | admin, member |
| GET | `/v1/api/saved-replies` | any authenticated role |
| GET | `/v1/api/saved-views` | any authenticated role |
| GET | `/v1/api/saved-views/fields` | any authenticated role |
| GET | `/v1/api/segments` | any authenticated role |
| GET | `/v1/api/segments/fields` | any authenticated role |
| GET | `/v1/api/sequences` | admin, member |
| GET | `/v1/api/sequences/{sequence_id}/runs` | admin, member |
| GET | `/v1/api/stages` | any authenticated role |
| GET | `/v1/api/status/message/{msg_id}` | any authenticated role |
| GET | `/v1/api/status/summary` | any authenticated role |
| GET | `/v1/api/tags` | any authenticated role |
| GET | `/v1/api/tasks` | any authenticated role |
| GET | `/v1/api/tasks/{task_id}` | any authenticated role |
| GET | `/v1/api/tenants/{tenant_id}` | admin |
| GET | `/v1/api/vector/summarize/{cid}` | any authenticated role |
| GET | `/v1/api/whatsapp/status` | admin, member |
| GET | `/v1/api/whatsapp/templates` | admin, member |
| PATCH | `/v1/api/automations/{automation_id}` | admin, member |
| PATCH | `/v1/api/companies/{company_id}` | admin, member |
| PATCH | `/v1/api/deals/{deal_id}` | admin, member |
| PATCH | `/v1/api/finance/dunning` | admin, member |
| PATCH | `/v1/api/finance/invoices/{invoice_id}/customer` | admin, member |
| PATCH | `/v1/api/finance/recurring-invoices/{schedule_id}` | admin, member |
| PATCH | `/v1/api/leads/bulk-update` | admin, member |
| PATCH | `/v1/api/leads/{lead_id}` | admin, member |
| PATCH | `/v1/api/modules/{module}` | admin |
| PATCH | `/v1/api/price-book/{item_id}` | admin, member |
| PATCH | `/v1/api/quotes/{quote_id}/status` | admin, member |
| PATCH | `/v1/api/roles/users/{user_id}/assignment` | admin, member |
| PATCH | `/v1/api/saved-replies/{saved_reply_id}` | admin, member |
| PATCH | `/v1/api/saved-views/{view_id}` | admin, member |
| PATCH | `/v1/api/stages/{stage_id}` | admin |
| PATCH | `/v1/api/tasks/{task_id}` | admin, member |
| PATCH | `/v1/api/tenants/{tenant_id}` | admin |
| PATCH | `/v1/api/tenants/{tenant_id}/credentials` | admin |
| POST | `/v1/api/activities` | admin, member |
| POST | `/v1/api/ai/ask` | any authenticated role |
| POST | `/v1/api/ai/replies/{convo_id}` | admin, member |
| POST | `/v1/api/ai/sentiment/{message_id}` | admin, member |
| POST | `/v1/api/auth/email/resend` | any authenticated role |
| POST | `/v1/api/auth/logout` | any authenticated role |
| POST | `/v1/api/auth/mfa/confirm` | any authenticated role |
| POST | `/v1/api/auth/mfa/disable` | any authenticated role |
| POST | `/v1/api/auth/mfa/enrol` | any authenticated role |
| POST | `/v1/api/auth/sessions/end-others` | any authenticated role |
| POST | `/v1/api/auth/users/invite` | admin |
| POST | `/v1/api/auth/users/invite/{invite_id}/resend` | admin |
| POST | `/v1/api/automations` | admin, member |
| POST | `/v1/api/automations/run-due` | admin |
| POST | `/v1/api/automations/{automation_id}/dry-run` | admin, member |
| POST | `/v1/api/billing/plan` | admin |
| POST | `/v1/api/bulk/jobs` | admin, member |
| POST | `/v1/api/campaigns` | admin, member |
| POST | `/v1/api/campaigns/{campaign_id}/resend-held` | admin, member |
| POST | `/v1/api/capture/form/disable` | admin, member |
| POST | `/v1/api/capture/form/enable` | admin, member |
| POST | `/v1/api/capture/form/rotate` | admin, member |
| POST | `/v1/api/chat/media/{media_id}/retry` | admin, member |
| POST | `/v1/api/companies` | admin, member |
| POST | `/v1/api/companies/merge` | admin, member |
| POST | `/v1/api/companies/{company_id}/attachments` | admin, member |
| POST | `/v1/api/companies/{company_id}/contacts` | admin, member |
| POST | `/v1/api/contacts` | admin, member |
| POST | `/v1/api/contacts/bulk-assign` | admin, member |
| POST | `/v1/api/contacts/bulk-delete` | admin, member |
| POST | `/v1/api/contacts/bulk-tag` | admin, member |
| POST | `/v1/api/contacts/merge` | admin, member |
| POST | `/v1/api/contacts/{contact_id}/attachments` | admin, member |
| POST | `/v1/api/contacts/{contact_id}/consent` | admin, member |
| POST | `/v1/api/contacts/{contact_id}/portal-link/revoke` | admin, member |
| POST | `/v1/api/contacts/{contact_id}/tags` | admin, member |
| POST | `/v1/api/custom-fields` | admin, member |
| POST | `/v1/api/deals/` | admin, member |
| POST | `/v1/api/deals/{deal_id}/attachments` | admin, member |
| POST | `/v1/api/deals/{deal_id}/close` | admin, member |
| POST | `/v1/api/deals/{deal_id}/notes` | admin, member |
| POST | `/v1/api/deals/{deal_id}/reopen` | admin, member |
| POST | `/v1/api/deals/{deal_id}/tags` | admin, member |
| POST | `/v1/api/email/send-email` | admin, member |
| POST | `/v1/api/exports/jobs` | admin, member |
| POST | `/v1/api/files` | admin, member |
| POST | `/v1/api/finance/invoices` | admin, member |
| POST | `/v1/api/finance/invoices/issue` | admin, member |
| POST | `/v1/api/finance/invoices/{invoice_id}/chase` | admin, member |
| POST | `/v1/api/finance/invoices/{invoice_id}/credit-notes` | admin, member |
| POST | `/v1/api/finance/invoices/{invoice_id}/issue` | admin, member |
| POST | `/v1/api/finance/invoices/{invoice_id}/pay-link/revoke` | admin, member |
| POST | `/v1/api/finance/invoices/{invoice_id}/send-document` | admin, member |
| POST | `/v1/api/finance/invoices/{invoice_id}/send-email` | admin, member |
| POST | `/v1/api/finance/invoices/{invoice_id}/void` | admin, member |
| POST | `/v1/api/finance/payments` | admin, member |
| POST | `/v1/api/finance/recurring-invoices` | admin, member |
| POST | `/v1/api/finance/recurring-invoices/{schedule_id}/run-now` | admin, member |
| POST | `/v1/api/imports/commit` | admin, member |
| POST | `/v1/api/imports/preview` | any authenticated role |
| POST | `/v1/api/inbox/conversations/{cid}/assign` | admin, member |
| POST | `/v1/api/inbox/followups/dismiss` | admin, member |
| POST | `/v1/api/ingest-keys` | admin |
| POST | `/v1/api/ingest-keys/{key_id}/rotate` | admin |
| POST | `/v1/api/inventory/products` | admin, member |
| POST | `/v1/api/inventory/products/{product_id}/adjust` | admin, member |
| POST | `/v1/api/leads/` | admin, member |
| POST | `/v1/api/leads/bulk-delete` | admin, member |
| POST | `/v1/api/leads/bulk-import` | admin, member |
| POST | `/v1/api/leads/{lead_id}/convert` | admin, member |
| POST | `/v1/api/mailboxes` | admin |
| POST | `/v1/api/mailboxes/{mailbox_id}/refresh` | admin |
| POST | `/v1/api/mailboxes/{mailbox_id}/sync` | admin, member |
| POST | `/v1/api/mailboxes/{provider}/authorize` | admin |
| POST | `/v1/api/mailboxes/{provider}/callback` | admin |
| POST | `/v1/api/messages` | admin, member |
| POST | `/v1/api/modules/profile` | admin |
| POST | `/v1/api/notifications/read-all` | any authenticated role |
| POST | `/v1/api/notifications/{notification_id}/read` | any authenticated role |
| POST | `/v1/api/price-book` | admin, member |
| POST | `/v1/api/quotes` | admin, member |
| POST | `/v1/api/quotes/{quote_id}/contact` | admin, member |
| POST | `/v1/api/quotes/{quote_id}/convert` | admin, member |
| POST | `/v1/api/quotes/{quote_id}/revise` | admin, member |
| POST | `/v1/api/reports` | admin, member |
| POST | `/v1/api/roles/` | admin |
| POST | `/v1/api/roles/users/{user_id}/assign` | admin |
| POST | `/v1/api/sales/targets` | admin, member |
| POST | `/v1/api/saved-replies` | admin, member |
| POST | `/v1/api/saved-views` | admin, member |
| POST | `/v1/api/segments` | admin, member |
| POST | `/v1/api/segments/preview` | admin, member |
| POST | `/v1/api/sequences` | admin, member |
| POST | `/v1/api/sequences/run-due` | admin, member |
| POST | `/v1/api/sequences/{sequence_id}/enabled` | admin, member |
| POST | `/v1/api/stages` | admin |
| POST | `/v1/api/tags` | admin, member |
| POST | `/v1/api/tasks` | admin, member |
| POST | `/v1/api/tasks/{task_id}/cancel` | admin, member |
| POST | `/v1/api/tasks/{task_id}/complete` | admin, member |
| POST | `/v1/api/whatsapp/send-template` | admin, member |
| POST | `/v1/api/whatsapp/send-text` | admin, member |
| POST | `/v1/api/whatsapp/templates` | admin, member |
| POST | `/v1/api/whatsapp/templates/sync` | admin, member |
| POST | `/v1/api/whatsapp/templates/{template_id}/submit` | admin, member |
| PUT | `/v1/api/auth/users/me` | any authenticated role |
| PUT | `/v1/api/auth/users/password` | any authenticated role |
| PUT | `/v1/api/contacts/{contact_id}` | admin, member |
| PUT | `/v1/api/custom-fields/values/company/{record_id}` | admin, member |
| PUT | `/v1/api/custom-fields/values/contact/{record_id}` | admin, member |
| PUT | `/v1/api/finance/invoices/{invoice_id}/document` | admin, member |
| PUT | `/v1/api/finance/payments-provider` | admin, member |
| PUT | `/v1/api/ingest-keys/{key_id}/feed` | admin |
| PUT | `/v1/api/leads/{lead_id}` | admin, member |
| PUT | `/v1/api/quotes/{quote_id}` | admin, member |
| PUT | `/v1/api/sequences/{sequence_id}/steps` | admin, member |
