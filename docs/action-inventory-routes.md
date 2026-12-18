# Every mutating route, and where it stands

A mutating route ends in one of three states: **reachable** from the screen,
**API-only** with a written reason, or **deleted**. There is no fourth state,
because "nobody calls it and nobody said why" is how a route rots into attack
surface with no user - and, in the other direction, how a capability the server
has stays invisible to the person who needs it.

This file is the ledger. The generated `crm_frontend/docs/action-inventory.md`
covers the other direction - controls and the endpoints behind them. Between
them every mutating route is accounted for in both directions.

## Settled

| Route | State | What it does, and why |
| --- | --- | --- |
| `POST /deals/{id}/reopen` | reachable | Board card and list row carry Reopen; the toast names the stage it returned to. Was API-only while the close dialog promised "reopening it is its own action". |
| `POST /finance/invoices/{id}/send-email` | reachable | "Send via Email" calls it: renders the PDF from the row, attaches it, includes the pay link when a provider is connected. |
| `POST /email/send-email` | API-only | Campaigns and other queued messages. It queues a template and attaches nothing, which is why an invoice must not go through it. |
| `DELETE /privacy/customers/{contact_id}` | reachable | Erasure on the contact screen behind password re-auth. The dialog says what is erased and what is kept (invoices stay, with the name they were issued under). |
| `POST /ingest/calendar` | API-only | What a third-party ingest key posts to; the key is minted in Settings, so the caller is outside this product by design. |

## Open

| Route | What is missing | What it needs |
| --- | --- | --- |
| `POST /activities/paste` | No screen calls it. It takes text a person has - a forwarded email, a note - and stores one activity per thing in it. | A capture control somewhere a person already pastes (the lead or contact drawer), or deletion. Building it is a feature, not a wire-up; deleting it loses a capability somebody built deliberately. Decide, then do one. |
| `POST /whatsapp/send-template` | No screen calls it. Templates can be created, submitted and synced in Settings, but nothing sends one. | Either the Inbox sends a template from a picker, or the route goes. Sending is what templates are for, so the first is the likely answer - but it is a screen, not a call site. |
| `POST /auth/users/invite/{invite_id}/resend` | The route mints a fresh link and retires the old one. Nothing in the product lists an open invitation, so there is no id to resend and an admin whose invitation was lost cannot re-send it. | A list of open invitations on the team screen (which needs a read route that does not exist) plus a Resend action. Small, but it is a backend read plus a control, not a wire-up. |

## The rule this file exists to keep

When a route is added, it goes in this table the same day, with one of the three
states. A route that is reachable needs nothing else here. A route that is
API-only needs the reason in the row. A route that is neither is a decision
waiting to be made, and this table is where it waits in public.
