# What is queued, what landed, what was refused

One line per item, so neither the person asking nor the person building has to
reconstruct the queue from a chat thread. `queued` means it was asked for and is
not on the tree; `landed` names the merge that carries it; `refused` says why,
in words somebody can disagree with.

The route table itself lands with the action-inventory branch. This file is the
list of work items, and it is edited in the same commit as the work, not
afterwards.

| Item | Asked | Status |
| --- | --- | --- |
| Phone numbers: one canonical value at the door, every match through it | 10:46 | landed, #356 (`cac2ef9`) |
| Phone numbers: the "+0" family, idempotence and the two-numbers refusal | 13:16 | landed, #357 |
| Phone numbers: parse by interpretation instead of stripping in order; national shape enforced; labels and extensions | 13:32 | landed, #358 - third pass on the same function, after "91 0<NAT>" kept the trunk zero behind the country code |
| Erasure: a zero-row result refuses, names the number and says which of the two causes it was | 10:46 | landed, #358 |
| Erasure: the dialog discloses that tasks written from the conversation go with it | 10:46 | landed, #358 |
| Erasure: prove `reply_suggestions` are removed; say what cannot be proved about `ai_calls` and file-stored media | 10:46 | queued - `reply_suggestions` is proven; `ai_calls` and file-stored media are the open half |
| Erasure: the audit row must survive the request that wrote it | 13:58 | landed, #359 - the row was written by the route after the service committed, so it was rolled back. Red proof is TWO failing tests, not three: the refused-erasure test asserts no row exists and cannot fail on a removed writer |
| Issuing an invoice writes an audit row | 13:58 | landed, #359 - the only row an issued invoice had was the create from its draft |
| A read model does not enforce a write rule: separate the shapes across the tree, proven by a bad stored value in every constrained column | 13:58 | landed, #360 - contacts, leads, products and the workspace name. Invoice lines and payments are deliberately NOT changed: the invoice list has a designed 409 that names the unreadable invoice, and its test asserts it |
| Chat message media: nothing is stored, because inbound image/audio/video/document is dropped at app/api/webhooks.py:403-405 and chat_messages has no media column | 14:13 | landed - see the inbound media row below |
| Inbound media: a photo, voice note, document or video a customer sends is fetched on arrival and kept | 05:19 | landed - the webhook writes a row and queues the media id (not the URL: it dies in five minutes), a worker fetches with the workspace's token, one storage interface with put and delete writes the bytes, a row per file carries type, size and key, and GET /chat/media/{id} serves it only to the workspace that received it. Over 10 MB is recorded as too large and not kept; a failed fetch says so on the message. Erasure and retention delete the file from the volume as well as the rows, and the erased sentence counts files. Red proof: with the webhook branch reverted, 11 of the 12 tests fail with no row where a file should be |
| National shape enforced and no silent coercion of a bare number into the workspace's country | 13:58 | landed, #361 - a bare ten-digit number starting 1-5 is refused unless it was written as a landline (country code or trunk zero) |
| One label list ("Call:" as well as "Mob:"); a plus must not change the reading of the same digits; "ext" with no digits gets the extension sentence | 13:58 | landed, #361 |
| The erasure no-op reads in the neutral register with the action taken away, not as a red failure | 13:58 | duplicate - landed at 03:31, see the row below; this copy was older and made the queue read as open |
| The team list's role control read "Membermember" and its email column was covered by it | 16:02 | landed, #363 - the label was rendered twice; the table's columns now have their own widths at 1440. At 640 the member rows stack instead: name and joined date, the address, then the role control and Remove, nothing clipped |
| A table that clips its only control on a narrow screen | 16:14 | fixed for the team list (stacked rows below 768px). Open as a class: the contacts list at 640 clips its email column and hides its last column, and the invoice register, deals list and audit trail have controls in their last column too - the fix belongs in one shared row pattern, not per page. The ScrollArea now draws a horizontal bar, which gives tables an affordance but does not stop the contacts email column being cut at 640 |
| A page header squeezed its title to make room for its actions | 16:18 | landed - one PageHeader component: below md the actions sit under the title. Contacts uses it; the other pages still write their own header, so the same class is open there |
| The public rate limiter failed open on the guess-a-token path | 16:55 | landed - split by consequence: the request counter still fails open (spam control) but counts and reports on /ops/limits, the attempt counter fails closed with a sentence when it cannot count |
| ops/harness_run.sh did not source the test environment | 19:14 | landed - the first attempt failed all five phases in ten seconds for want of ENCRYPTION_KEY; the runner sources /tmp/testenv.sh when it exists |
| A 500 from the provider replaced the true "we could not confirm it was sent" with "nothing you did caused it" | 19:23 | landed - the route's own sentence is allowed through the 500 body, with a test that a RuntimeError mid-send answers it |
| The invite refusal said "There is no role with id 4" for a role that exists in another workspace | 19:23 | landed - "That role is not available in this workspace", which is true whether the id is missing or somebody else's |
| ops/demo_stack.sh wrote the bundle hash into source_hash | 19:23 | landed - the stamp now carries the source hash the harness computes, so a demo build is not refused as stale |
| ops/harness_run.sh status could read "running" for a runner that had died | 19:23 | landed - every state carries a time, and status says whether the verdict can still change |
| The thread showed an unconfirmed message as an ordinary delivered bubble | 19:31 | landed - the bubble says "Not confirmed: WhatsApp did not confirm this was sent" with Send again; a confirmed message beside it renders plainly (screenshot) |
| ops/demo_stack.sh could not start the API | 19:31 | landed - it sources /tmp/testenv.sh and puts /tmp/piltarget on PYTHONPATH, so the secrets and PIL are there; the stack comes up end to end now |
| A page header squeezed its title at 640 | 19:33 | landed for Finance, Deals, Tasks and the audit trail too - each stacks its actions under the title below md; Contacts uses the shared PageHeader, the other four keep their own markup because their actions embed sheets |
| The Settings tab strip clipped "Workspace" at 640 | 19:33 | landed - three across below md instead of seven, all seven tabs readable |
| The contacts list cut its Created column at 640 | 19:33 | landed - rows stack below md (name and date, address, phone), the table stays above md |
| Save Changes sat on the Phone Number field at 640 | 19:36 | landed - the footer has its own space under the field (measured: button top 576, field bottom 552, no overlap); 1440 unchanged |
| A reopen whose trail names a stage we no longer have answered 500 | 21:29 | landed - _stage_before_close only returns a stage in OPEN_STAGES and falls back to negotiation, with a test that writes a "contacted" close row |
| The read-model sweep covered only contacts, leads and products | 21:29 | landed, #393 - activities, the audit feed and notifications plant a bad-but-storable row and assert 200, and the sweep now covers campaigns, WhatsApp templates, files and exports too. Campaigns was the real one: bulk_jobs.channel, language_code and status are nullable while the response model wants a str on each, so one NULL row answered 500 for the whole board, and a bulk_messages row with a NULL status broke counts the same way. One _job_fields helper now feeds list and detail. Templates refuse the bad value at their CHECK constraints, and files (404 "no longer stored") and exports (409 not ready, 410 expired) already said so in sentences |
| An invitation could be resent but never withdrawn | 23:31 | landed - DELETE /auth/users/invites/{id} closes the link (the accept path already refuses a closed one) and writes an audit row; the Team card lists invitations waiting with a Withdraw button, proven in the browser: the row was there, the click removed it, and the API tests prove the link stops working |
| A message save reported "Nothing was changed" when the broker was down | 03:31 | landed - the row commits before the queue call, so a dead broker is logged against the message id and the save answers 201; test asserts the row exists with the queue raising |
| POST /v1/api/messages ignored an Idempotency-Key | 03:31 | landed - reserve/complete/release wired in, so a retry with the same key answers the first message; test asserts one row and the same id |
| The erasure no-op looked like a success and kept its button | 03:31 | landed - "Nothing was erased: this workspace holds no messages, conversations or tasks for +91…" in the neutral register, and the action is taken away; vitest covers both the named success and the no-op |
| An invited person was told to confirm an address nobody wrote to | 16:02 | landed, #363 - an admin typed the address and vouched for it, so the account is created confirmed |
| An admin's invite refusal names the roles this workspace can invite as | 15:52 | landed, #362 - "Role not found in this workspace" left the admin with nothing to act on. The invite path itself works with a workspace role id, as owner and as the app role; the 400 comes from a role id that is another workspace's |
| A send that fails because the number is not on WhatsApp says so, names the number, and offers a different number or a call | 15:52 | landed, #362 - Meta's own sentence no longer reaches the person; it stays in the log |
| A 2xx with no message id is not a sent message | 15:55 | landed, #362 - answers 202 "unconfirmed" with a sentence, and keeps the row so it can be resent |
| The read-model sweep grows to campaigns, WhatsApp templates, files, exports, the audit feed, activities and notifications | 15:52 | duplicate - landed at 21:29, see the row above; this copy was the older request for the same sweep |
| Contact marked as not-on-WhatsApp when the only number is a landline, shown in the Inbox and the send dialog | 11:37 | landed, #399 - the contact and lead read models carry whatsapp_reachable, computed through phones.mobile_phone, the same function the send door refuses with, so the screen and the door cannot disagree about one number. The lead's WhatsApp tab now says the number is a landline and shows no send box instead of letting Meta refuse the message after it was typed. Red proof: the frontend test fails on the old component, and the field does not exist on the old read model |
| Message idempotency: an `Idempotency-Key` on `POST /v1/api/messages`, wired through `app/services/idempotency.py` | 10:46 | duplicate - landed at 03:31, see the row above; this copy was older and made the queue read as open |
| Message save must not claim "Nothing was changed" when the broker is down | 10:46 | duplicate - landed at 03:31, see the row above |
| Reopen must not 500 on a stage the product no longer has | 10:46 | duplicate - landed at 21:29, see the row above |
| The deals board's total comes from the same source Reports uses, or the board says it is a page | 11:36 | landed, #385 (`7450cd6`) - the header total is the pipeline total, and a column that is only what this page loaded says "None on this page" rather than reporting a smaller number as the total |
| Recurring retainer schedules get a real test: a run, a next run in the past, an edit between runs, the refusal path | 11:36 | landed, #394 - three of the four were already covered and are cited rather than rewritten (test_a_due_schedule_issues_one_invoice_priced_like_a_hand_written_one, test_a_long_gap_issues_once_and_records_the_dates_it_moved_past, test_editing_the_lines_changes_the_next_invoice_only, and the refusal pair). The two real gaps: run() caught a schedule that threw, logged it, rolled back and added no outcome, so the nightly sweep counted failed: 0 for a workspace where a retainer was never invoiced - it now returns a failed outcome naming the date it was working on, with the exception's words left in the log; and interval_count was only ever 1 in the tests, so a quarterly AMC stepping three months was unproven. Both proven red first |
| A retainer created just after midnight in IST is not due until the next night | 00:43 | landed, #395 - the sweep compared next_run_on against the UTC date while the create path stored the workspace's local date, so for the first hours of every Indian day the two sides were on different days. The defect was the disagreement, not the zone: app/core/clock.py answers today() once, in the workspace's zone (Asia/Kolkata, with a per-workspace timezone named in the code as the thing to add when he sells outside India), and all nine places in the recurring path ask it - the sweep task, run_schedule, run, and the six the API used for the is-due flag and the detail. A unit test pins the conversion and fails if any of those three files answers today for itself, and an integration test proves a schedule starting on the workspace date is due on it whatever the UTC date says |
| Every task and background job that catches a broad exception lands its failure in a count or a row, not only a log | 00:43 | landed, #396 - the sweep walked all 25 broad catches in app/tasks and found three more instances. dunning_tasks counted nothing for a workspace that threw, the same shape as the recurring sweep. scheduler.check_scheduled_jobs moved a job to "queued" before dispatching it, so a dispatch that failed left a campaign that will never send looking exactly like one about to, for ever - it now marks the job failed and returns dispatched/failed. ai_tasks swallowed the embedding's own retry request in its catch-all, so the path ran once and never again, and a sentiment failure existed only in a log. What already held: email_tasks and whatsapp_tasks mark the row failed and retry, retention_tasks returns an error per workspace, event_tasks re-raises for Celery, ai_tasks' pending-embedding query picks up anything missed. Left alone with a reason: activity_tasks breaks the batch when one row fails to embed, so a poison row stalls the rest of that workspace's backlog - a different defect, queued below |
| A poison row stalls the embedding backlog for its whole workspace | 01:30 | landed, #398 - embed_missing broke its loop on the first row that failed to embed, so every row behind it in that workspace waited for ever and the task returned a number that looked fine. It now skips the row and counts it, returns Embedded(embedded, skipped), and the task reports both. Red proof: with the break put back, the row behind the bad one is never embedded (1 of 2) |
| Delete `POST /activities/paste` and record where the capability lives | 10:30 | landed, #392 - the route parsed a forwarded email or a calendar export from a member session; no screen reached it and the only callers were its own tests. Deleted, and the capability is `POST /v1/api/ingest/email` and `POST /v1/api/ingest/calendar`, which parse the same formats, deduplicate by message id and are tested in test_ingest.py and test_ingestion_idempotency.py. A test now fails if the route comes back |
| The gate refuses to continue when the sha or the tracked tree moves under a run | 10:30 | landed, #391 - ops/gate_lib.sh hashes every tracked file and reports whether the tree is the commit; the gate stops before Postgres when it is not, and both verdict lines carry TREE= beside SHA= |
| Send a template from the Inbox composer (branch `feature/send-a-template`) | earlier | queued, and the branch is no longer on the remote - checked 01:52. Either it landed under another name or it was dropped; the work has to be found before it is rebuilt |
| Pay link: revoke is final, a fresh link beside it, no expiry and no auto-close, driven in the browser | earlier | landed, `9aacf2d` - the minted link opened with the amount, Cancel pay link warned that the link already sent stops working, confirming bumped the invoice's version, the old link answered 410 "This payment link was cancelled - the business cancelled this link... Ask them to send a new link", and the new link opened with the amount. That same proof found the dead Pay button, which is why #384 exists |
| The action inventory itself: context hop, allowlist reasons, planted-control red proof, wired into the gate | earlier | landed, #400 - the generator reads the frontend source with the TypeScript parser and resolves every pressable control to the api call its handler reaches, following a local function, an inline arrow, a React Query hook, a prop (with the parent that supplies it), a context provider function, a useState setter and a conditional handler. A control that reaches no endpoint needs a written reason in `crm_frontend/docs/action-inventory-allow.json`; a call to a route the app does not serve fails. 392 controls: 88 act, 9 passed-in, 287 local UI, 8 with reasons. `ops/gen_routes.py` regenerates the whole route table from `app.routes` (221 routes on this tree). It runs in `ops/gate.sh` as its own slice, seconds and no database, and a planted control calling an unserved route turns it red - proven in `tests/unit/test_the_inventory_runs_in_the_gate.py` |
| The controls whose label promises work, read one by one | 03:18 | landed, #401 - every control with a work-promising label that reaches no endpoint was read and classified: 18 of them, all steps in a flow that ends at an endpoint (a dialog that opens, a composer that fills, a draft rule persisted on save), plus the 24 Cancels, which close forms that were not submitted. The list is `crm_frontend/docs/action-inventory-labels.md`. Reading it found a bug in the reader: `endpointsIn` looked a called function up by `callee.name`, which is undefined on an Identifier, so every handler that called a local helper was filed as "changes only what is on the screen" - a Save that PATCHes /tasks/{id}, a Copy pay link that mints one. 28 controls were in that bucket; the fixed lookup moves 116 controls to reaching an endpoint, up from 88 |
| The route table the inventory reads is compared with the app | 03:18 | landed, #401 - all_routes.txt is generated from app.routes and the inventory trusts it, so a route deleted without regenerating the table would leave the gate green on a control that reaches nothing. `test_the_committed_route_table_is_the_apps_own_route_table` fails in both directions, proven red by deleting a line. write_routes.txt, role-matrix.md and expected_schema.sql were already pinned; all_routes.txt was the one that was not |

| The erasure proves the bytes, and clears the questions that named the customer | 03:41 | landed, #402 - the answer says "files ... actually on the volume and are now gone" and every test around it read rows, which is not the same claim. Three instances of one class. (1) The media rows went and the bytes stayed: the test now reads the file from the store before the erasure and expects the store to refuse it after, proven red by making delete() claim success without unlinking - the count still said 1 and the photo was still readable. (2) `ai_calls` was never touched, so the question typed about a customer and the arguments the model asked for outlived the messages they were about; the personal half (question, arguments, error) is cleared for every call that named the erased number in either column, in both spellings, and the audit half stays because it is what makes an answer traceable and it names nobody. (3) delete() answers "it is gone" for a file that was never there, so a row whose file the volume had lost counted as a file removed; VolumeMediaStore.exists() is asked first now and only what was there is counted. The dialog names "assistant questions" beside the rest, pinned in vitest and proven red by removing the line. What the sweep found and left, with a reason: `stored_files` (tenant-level uploads with no contact), `export_jobs` (a workspace export with its own expiry), and the invoices, quotes, deals and consent rows the service's own docstring names as deliberately kept |
| An allow reason named the wrong endpoint, and eighteen audited controls had no reason at all | 04:07 | landed, #403 - the audit's own findings, both about the allow file. (1) InboxPage "Send an invoice into this chat" said the composer's send is "the one that reaches POST /messages"; the panel's send reaches POST /finance/invoices/{id}/send-document, which is inventoried as its own control at InboxPage.tsx:720. The substance was right - the select only fills the caption - and a reason citing the wrong endpoint is worse than none, because it teaches the next reader to trust a wrong fact. (2) The eighteen controls whose label promises work were inventoried with the default sentence, "changes only what is on the screen", which is true and useless for exactly the ones a person would question. Each now has a written reason naming the endpoint its flow ends at, and the generator prefers a written reason over the default. Two tests pin it: every route a reason cites must be in ops/all_routes.txt (red by citing POST /does-not-exist), and every row of docs/action-inventory-labels.md must have a written reason (red by deleting the Campaigns row). The limit, stated: the route test catches a reason that cites a route the app does not serve, not one that cites a real route belonging to a different control - POST /messages is a real route, which is why the first defect passed it |
| Nothing proves the assistant route writes an ai_calls row naming a number | 04:07 | landed, #405 - the erasure's half was proven on rows the auditor wrote by hand, because POST /ai/ask answers 503 without a provider key, so nothing showed that a question asked here lands a row naming a customer at all - if it did not, the erasure would be a promise about a table nothing writes to. The test drives the real route with the scripted model the ask tests already use (a stub client, no key), asks "what did +919400000031 last ask about?", and asserts the row carries the question verbatim, the workspace, the user and an expiry. It then asks a second question about nobody in particular, erases the customer, and asserts exactly one row was cleared, its audit half survived (outcome, model, row count) and the second question still reads as it was asked. Proven red twice, one mutation per half: with the record's question nulled the first assertion fails, and with the erasure's scrub removed the clear fails

| A table that clips its only control on a narrow screen | 05:11 | landed, #404 - three screens, three different failures of one class. The invoice register scrolled and was a tab stop, so its control was past the right edge until you scrolled; the deals list scrolled but was not a tab stop, so a keyboard could not reach the last column at any zoom; the audit trail had `overflow-hidden`, which does not scroll at all, and its last column was cut off with nothing to say so. One wrapper instead of three fixes: `src/components/ui/scrollable-table.tsx` is an `overflow-x-auto` region that is also a tab stop with a name, used by all three, and the register and deals list hold their last column against the right edge with the row's own background so the columns move under the control rather than past it. Checked at 640 in the running app with a screenshot of each: the register shows the actions menu on every row at the right edge with the amount cut behind it, the deals list in list view the same, and the audit trail scrolls to its last column. At 1440 nothing changes. `src/tables-at-640.test.tsx` has one test per screen, asserting the region exists, scrolls and is a tab stop; the deals and audit tests are red on the pre-fix pages, and the register's test pins what was already right rather than proving a change - said here because a test that cannot fail on the old code is not evidence of a fix |

| A deal can be opened for a customer who has no lead, from the Deals screen | 07:45 | landed, #406 (`c219236`) - POST /deals/ existed, tested and unreachable: the only way to open a deal was to convert a lead, so a repeat order from an existing customer had nowhere to go. deals.lead_id is nullable, contact_id arrives for that case, and `ck_deals_has_an_owner` says a deal has one or the other. The New deal dialog is on the Deals screen with the Customer/Lead toggle, and "Open the deal" stays disabled until an owner is picked. One resolver, `app/services/deal_identity.py`, answers whose deal it is for every read - the same reason clock.py exists. Deleting a lead re-homes its deals to the customer the lead named; deleting a contact that still has deals is refused in words ("this customer has 3 deals") rather than taking the deals with it. Both halves proven red by mutation: remove the re-home and both lead-delete tests fail; disable the contact guard and the FK violation is the defect itself |
| A deal carries what a forecast is made of: close date, probability, lost reason | 07:45 | landed, #406 (`c219236`) - expected_close_date, probability and lost_reason on the row. Probability defaults from the stage when nobody sets it, is overridable by hand, and is STORED: every screen and the forecast read that number, never the stage's suggestion again. A lost deal refuses to close without a reason. Then the class sweep found the second copy: `app/reports/service_report.py` carried its own STAGE_PROBABILITY (qualified 25, negotiation 75, where the product says 30 and 70) and multiplied the weighted pipeline out from the STAGE, so the report gave a deal a different number from the screen that created it. It now multiplies out the stored probability, the duplicate table is gone, and `test_the_weighted_forecast_reads_the_stored_probability` fails on the old code. 0074 backfills the stage suggestion on OPEN deals only and only where nothing is stored, so the first forecast does not read zero on 212 real deals and a number a rep typed is never overwritten |
| A deal carries its own notes and its own files | 07:52 | landed, this PR - a note is an `activities` row with channel 'note' and a new `activities.deal_id`, so it belongs to the deal rather than to the customer's record where the next deal on that customer would read it as its own; it is also written on the customer behind it, and whose customer that is comes from deal_identity. A file is `stored_files` - the store expense receipts already use - plus a `deal_attachments` link, so there is one file store in this product rather than one per feature, and the upload keeps its byte-sniffing, size cap and named refusal in the one place that already had them. Five routes: write a note, read the notes, attach a stored file, list the files, download one, detach one; a viewer reads and does not write. A download is scoped to the workspace AND the deal, so a file hanging off another deal is not this deal's to hand out. Deleting a deal leaves the note with the customer (SET NULL) and removes only the link. Eleven tests in `test_a_deal_carries_its_own_notes.py`, each proven red by its own mutation: the stage weighting put back, the deal scope removed from the download, the customer dropped from the note |

| A form a shop can put on its own website, that writes one lead | 11:47 | built, this PR - the first endpoint anybody on the internet can write to. Off until the workspace turns it on; two ceilings (per network, per form) counted before anything is written; a honeypot answered exactly like a good submission and stored nowhere; field caps on the request model; and ONE answer for a real token, a fake token, a caught bot and a written lead, so the endpoint cannot be used to find out which shops are on this product. A submission becomes a lead on the owning workspace, phone in canonical form, source web_form recorded (the provenance check was widened rather than borrowing "api"), and what the person wrote on the lead's timeline. Seven tests, two proven red by mutation. Still to come in this item: the screen that shows the token and the copy-paste HTML, and the shared styled file picker that Import and the deal panel both need |

## The name

The product is **Lyxa**. The rename landed as its own change, on his instruction: "since it's public, renaming
is a priority". Everything a person reads says Lyxa - the sidebar, the sign-in and register pages, the invoice
and email templates, the assistant's own name, the README and DESIGN docs, the CI workflow and the box scripts.
Three strings deliberately still say northstar, because they are storage and provider identity rather than
branding, and changing them would move data or send mail from a domain that does not exist:

- `FILE_STORAGE_DIR`'s default (`/tmp/northstar-files`): where files already are on disk.
- `PLATFORM_SENDING_DOMAIN` (`send.northstar.app`): the domain the product sends from until a real one is set.
- the local embedding model's tag (`northstar-local-hash-1536`): stored next to every embedding, so renaming it
  would orphan the index that already exists.

The gate's lock path (`/tmp/northstar-gate.lock`) is left alone for the same kind of reason: it is a runtime
identifier that tooling already knows, and renaming it mid-flight would be a change with no benefit.

## What is left, in order

The audit queue is empty. Every item Main set is landed: the paste route, the campaigns board's NULL row, the
retainer that throws, one definition of today, the broad-catch sweep, the poison row, the landline marker, the
action inventory in the gate, the route table pinned, the label audit, the erasure's second half, the allow
reasons written and pinned, the 640 clipping, and the assistant record proved to name the customer it was
asked about.

The capability tranche from the checklist's missing table stakes, in the order Main approved:

1. create a deal from the Deals screen - landed, #406.
2. the deal record a rep can fill in - landed, #406, plus the stored-probability sweep.
3. notes and attachments on a deal - landed, this PR. The same panels for a contact and a lead are NOT done;
   the contact timeline already shows activities and is where a note about a customer goes today.
4. CSV import for contacts - next.
5. lead capture from a hosted form - landed, #415. It is the first
   public unauthenticated write endpoint in the product. What it does: off until a workspace turns it on; a
   honeypot; a body cap; a ceiling of 200 an hour per form with a flood stop of 1,000 an hour per network; one
   answer for every outcome (unknown token, off, honeypot, over a ceiling, no name, written) with the same time,
   so the endpoint cannot be used to find out which tokens are real; a plain form post as well as JSON, because
   the snippet a shop pastes has no script in it; and a count of the enquiries a ceiling refused, shown on the
   screen so none is lost in silence. What is NOT done: no captcha, no email or SMS to the person who wrote in,
   no field for which shop location the enquiry belongs to, and the lead always lands unassigned.
6. saved views and smart lists - landed, #416. A view stores the list
   endpoint's own arguments and nothing else (leads: statuses, owner_id, created_after, q; deals: q, lead_id,
   contact_id; contacts: q, sort, order), validated on the way in against that screen's vocabulary, so a view
   can only ever show a list the screen could already show - it is a smart list, re-resolved every time it is
   opened, not a saved copy of rows. Name unique per workspace and screen. Viewer reads, member changes.
   Tests include the one that matters: the ids a view shows equal the ids the same filters give when passed to
   the list endpoint directly. The control is on Leads (with a new status filter, because a view of "everything"
   is the screen you already have) and on Contacts; Deals has no filter UI yet so it has no bar - a control there
   would save nothing. Driving it at 640 showed the table's last column - the only action on a lead - past the
   right edge with nothing saying so; below md the rows are cards with the trail and Convert beside the name, the
   same pattern the contacts table already used. Also fixed here: leads.status had no database default, so any
   insert that did not name it wrote NULL and one NULL row failed the list endpoint's response validation for the
   whole workspace (205 seeded rows were that). Now server_default 'new' with a backfill, and a test that creates
   a lead through all three doors - typed in, imported, the website form - and then inserts one with no status at
   all to prove the database fills it.

7. automations: trigger, wait, send - landed, #419. A rule watches one thing
   (a lead is added, a deal moves stage), waits a set time, then does one thing (creates a task, or sends a
   message from a template). Five routes: list, create, change, delete, and the runs a rule has made; plus a
   dry run and the worker's run-due door. A new rule is saved OFF and switching it on is a separate click.
   Consent is asked at the moment a message goes out, not when the rule was written, so a rule that ran for a
   month stops by itself when a customer withdraws; the refusal is written on the run with its reason instead
   of vanishing. Running the same event twice does not message twice. Every rule is tenant-scoped, and a
   stranger's id reads as "no such rule" on every route including the runs list. The screen is a Rules tab in
   Settings: the rules, their on/off state, and a dry run that answers what this rule would do to one real
   record right now without writing anything - and says "this rule is off" first when it is off, rather than
   describing a task it would not create. What is NOT done: no waits that survive a worker restart as a
   scheduled job (a run's due_at is checked by the worker's tick, so a rule due at 3am runs on the next tick),
   no conditions beyond the trigger (no "only if the deal is over a lakh"), no branch or multi-step rules, no
   email templates wired yet - send_template takes a template id the Templates screen already owns, and only
   the WhatsApp channel is wired through the consent service, and nothing in this build touched a real
   provider. Also: the rules are created through the screen or the API only; there is no seed of starter rules.

8. many intake doors, one ledger, first source kept - BUILT, this PR, not merged yet. The hosted form was one
   door; a shop that already has a website should not have to replace its form to use this product. So there are
   now two more ways in: the shop's own form with its own field names (your-name, mobile, e-mail, enquiry - all
   understood, anything unrecognised ignored), changing only the action URL, and a JSON webhook for a script or a
   tool. Both go through the same abuse story the hosted form already had: one answer for every outcome so a
   stranger cannot find out which tokens are real, a body cap, a honeypot field if one is posted, and the same
   per-form and per-network hourly ceilings. The substance is what happens to the person: someone who writes in
   through the form and then through the webhook is ONE lead, with the second enquiry on their timeline, and the
   door they first came through is the one recorded - a later door does not overwrite it, or "first source" would
   mean "latest source". The consent basis on that first receipt is kept for the same reason. The screen's capture
   card now shows the webhook address beside the form's, with the field names it understands written out.
   What is NOT done: the payment-provider door (a subscription event dropping a new customer into the ledger) is
   not built; no page-view or site-behaviour door; the merge is by canonical phone and then by email, so a person
   who writes in with neither a phone nor an email is a new lead every time; nothing here touched a real provider.

9. evidence instead of scores, with revisit alerts - PARTLY BUILT, this PR. The question a shop asks is
   "who has been looking at the price page", and the answer is the pages and the count, never a score, a ranking by
   intent or a badge saying somebody is hot. What is built: a page-view beacon the snippet posts to (public,
   answered the same way whatever happens, capped per form and per network), the views stored against the page's
   own random visitor id, and the stitch that attaches a browser's unnamed views to the person when that browser
   writes in through the form - only rows that belong to nobody move, so a shared browser cannot hand one person's
   history to another. Two read routes: who opened a page (named people only, most views first, inside a window)
   and one person's pages in order. The assistant has a matching tool, `who_opened_pages`, so "who keeps coming
   back" is a question it can answer from the same evidence the screen would show.
   The screen is "Who's looking", in the sidebar for every workspace with leads: a page, a minimum number of views
   and a window, and the people who match with their counts and the first and last time - counts, never a score,
   which is the whole point. The pasteable page-view script now sits beside the form snippet on the capture card,
   and "Copy with page views" gives both in one paste: a random id in the visitor's browser, the page it opened,
   and the hidden field that makes the form submission that person's. The revisit alert is built: when a browser
   already attached to somebody comes back after a real gap, the person who owns that customer gets one bell a
   day saying what was opened and when they were last here - and it says what happened, not what it means. The
   bell has a workspace switch, and turning it off stops the notice rather than the record. A lead's own record
   now shows the pages that person opened, counted, with the same "what it means is yours" line. What
   is NOT done: nothing follows a visitor across devices, and a returning visitor's earlier views are only
   attributed once they have identified themselves - which is the rule, not a gap.

Not build items and not mine: the repository going public (Syed's click) and Razorpay test keys.

What is not done, and is not a build item: CI is red on every run for the billing reason (private repository,
exhausted minutes) with zero steps, so the gate and the harness here are the evidence, not GitHub. The
repository is still private and the flip is Syed's click.
