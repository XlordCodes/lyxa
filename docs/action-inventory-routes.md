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
| The erasure no-op reads in the neutral register with the action taken away, not as a red failure | 13:58 | queued |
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
| The read-model sweep grows to campaigns, WhatsApp templates, files, exports, the audit feed, activities and notifications | 15:52 | queued |
| Contact marked as not-on-WhatsApp when the only number is a landline, shown in the Inbox and the send dialog | 11:37 | queued |
| Message idempotency: an `Idempotency-Key` on `POST /v1/api/messages`, wired through `app/services/idempotency.py` | 10:46 | duplicate - landed at 03:31, see the row above; this copy was older and made the queue read as open |
| Message save must not claim "Nothing was changed" when the broker is down | 10:46 | duplicate - landed at 03:31, see the row above |
| Reopen must not 500 on a stage the product no longer has | 10:46 | duplicate - landed at 21:29, see the row above |
| The deals board's total comes from the same source Reports uses, or the board says it is a page | 11:36 | queued |
| Recurring retainer schedules get a real test: a run, a next run in the past, an edit between runs, the refusal path | 11:36 | queued |
| Delete `POST /activities/paste` and record where the capability lives | 10:30 | landed, #392 - the route parsed a forwarded email or a calendar export from a member session; no screen reached it and the only callers were its own tests. Deleted, and the capability is `POST /v1/api/ingest/email` and `POST /v1/api/ingest/calendar`, which parse the same formats, deduplicate by message id and are tested in test_ingest.py and test_ingestion_idempotency.py. A test now fails if the route comes back |
| The gate refuses to continue when the sha or the tracked tree moves under a run | 10:30 | landed, #391 - ops/gate_lib.sh hashes every tracked file and reports whether the tree is the commit; the gate stops before Postgres when it is not, and both verdict lines carry TREE= beside SHA= |
| Send a template from the Inbox composer (branch `feature/send-a-template`) | earlier | queued, built and ungated |
| Pay link: revoke is final, a fresh link beside it, no expiry and no auto-close, driven in the browser | earlier | queued |
| The action inventory itself: context hop, allowlist reasons, planted-control red proof, wired into the gate | earlier | queued, built on `action-inventory` |
