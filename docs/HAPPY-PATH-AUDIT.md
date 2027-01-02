# The happy-path audit

**The class.** A feature built for the path it was designed on, and never for the state it actually meets.
Three questions of every route and every screen:

1. What happens when the setting is off, or has never been set?
2. What happens when there is nobody to act - no owner, no admin, no assignee, no recipient, a user who left?
3. What happens when the data is not the shape it expects - empty, null, a list where an object was
   expected, a number where a string was, a record from another workspace?

**How this list is built.** Module by module, by reading the route and the service behind it, and by asking the
three questions of each. Every item below was read, not assumed. Each is marked:

- **FIXED** - it was wrong, and the fix is in this repository.
- **DELIBERATE** - it was already handled, and the reason is recorded here so the next person does not have to
  re-derive it.
- **OPEN** - it is wrong and not fixed yet, with what it would take.

A module that is not listed here has not been swept yet. The count at the bottom is the honest total, not a
percentage.

## Leads and lead capture

1. **FIXED - a form submission was never rotated.** `lead_capture.submit` built its `Lead(...)` by hand with no
   owner, so every enquiry from the public form arrived unowned while the workspace's setting said leads were
   being spread. `owner_for_new_lead` is now the one funnel every creation path calls.
2. **FIXED - an import put every row on the importer.** `bulk_create_leads` now asks per row.
3. **FIXED - the rotation dealt to a viewer.** `round_robin.next_owner` now reads
   `assignment.assignable_members`, which is admins and members only.
4. **FIXED - unowned was invisible.** `?unowned=true` on the leads list, plus an Owner filter and an unowned
   marker on the screen.
5. **DELIBERATE - a lead whose owner left is left unowned.** Deleting a user nulls the owner rather than
   reassigning, so the record survives and the leads list can now show it. Reassigning automatically would be a
   decision the workspace did not make.
6. **DELIBERATE - no fallback chosen means the first admin.** This product has no owner column on a workspace, so
   "the workspace owner" is the first admin by id. Recorded in `round_robin._fallback_owner`.

## Sequences (`app/services/sequences.py`)

7. **DELIBERATE - every stop is named.** A run whose sequence was switched off, whose step was removed, whose
   subject is gone, whose record has no customer, or whose customer has not consented is stopped or skipped with
   a sentence on the run: "The sequence is off, so it stopped here", "The record this was about is gone", "This
   record has no customer to message". A failed send is caught per run so one bad send does not stop the queue.

## Dunning (`app/services/dunning.py`)

8. **DELIBERATE - the task always has somebody.** `_task_owner` uses the customer's owner and falls back to the
   workspace's first admin, because "a task nobody owns is a task nobody does".

## Campaigns and bulk sending (`app/services/campaigns.py`)

9. **DELIBERATE - a contact with no address on the channel is skipped, and recorded.** They get a `BulkMessage`
   row with `status="skipped"` and a reason, so the campaign's report accounts for every contact the segment
   matched rather than silently dropping them.

## Notifications (`app/services/notifications.py`)

10. **DELIBERATE - nobody to tell is not an error.** `notify` returns False when there is no recipient or no
    workspace, and never raises: a bell that cannot be rung must not undo the work it describes.

## Page views (`app/services/page_views.py`)

11. **DELIBERATE - an ownerless lead still rings a bell.** `_workspace_admins` is the fallback recipient list, so
    a returning visitor on a lead nobody owns still tells the people who run the workspace.

## Assistant tools (`app/services/ai_tools.py`)

12. **DELIBERATE - arguments are validated against each tool's own schema.** Unknown keys are refused, required
    keys are enforced, types are checked (a bool is not an integer), and every handler guards an optional
    argument with `args.get(...)` before subscripting it.

## Email (`app/services/email_service.py`, `channel_credentials.py`)

13. **DELIBERATE - no key means no send, and it says so.** `EmailSuppressed` with a sentence rather than a
    provider error. WhatsApp credentials raise `CredentialsNotConfigured` rather than falling back to the
    platform's number, so a misconfigured workspace cannot send from somebody else's identity.

## Money (`invoice_issue.py`, `recurring_invoices.py`, `api/pay.py`)

14. **DELIBERATE - issuing refuses by name.** No contact in this workspace, and a contact with no state on their
    address, are both refused with a sentence naming what to fix.
15. **DELIBERATE - a recurring invoice with no customer email is still issued.** The mail failure is recorded on
    the run and the invoice is there to send by hand.
16. **DELIBERATE - the pay page with no provider says so.** "Online payment is not switched on for this business
    yet" instead of a broken button.

## Identity and access (`authentication/router.py`, `rbac_service.py`)

17. **DELIBERATE - the last admin cannot be removed or demoted.** Both routes refuse with a sentence, and the
    audit trail keeps its history when a member leaves (actor nulled, email copied first).

## Imports (`app/services/import_service.py`)

18. **DELIBERATE - an imported contact and deal belong to the importer.** `owner_id`/`seller_id` are set from the
    person running the import. Leads are the exception, because the workspace's own setting says leads are
    spread, and that is what item 2 fixed.
19. **DELIBERATE - a deal with no stage lands in the default stage.** `deal_stages.default_stage` rather than a
    null stage the board cannot render.

## Ingest (`app/api/ingest.py`)

20. **DELIBERATE - the body is checked before it is used.** Not JSON, not an object, over the size cap, a
    recipient as a list rather than a string: each is answered with its own sentence and a 4xx, and an unknown
    key is a 401 that says a valid ingest key is required.

## Retention (`app/tasks/retention_tasks.py`)

21. **DELIBERATE - null means keep forever.** Both retention settings are read by the sweep and filtered on
    `isnot(None)`, so a workspace that never set them keeps everything.

## Automations (`app/services/automations.py`)

24. **FIXED - a task a rule creates had no owner.** `_create_task` built its `Task` without one, while every other
    way of writing a task down gives it an owner and the Task model says in its own comment that "a task nobody
    owns is a task nobody does, and the sweep would have nobody to notify". The task now goes to the person who
    owns the record the rule fired on, then to whoever wrote the rule, then to the workspace's first person - the
    chain the dunning task already used. `tests/integration/test_a_task_from_a_rule_has_somebody.py` (2) proves it
    and both tests fail with the owner removed.

## Sales summary and reports (`app/reports/service_report.py`)

25. **FIXED - a month-boundary test that only passed for part of the day.** The summary groups money by month with
    `date_trunc("month", ...)`, which uses the database session's timezone, while the test computed the month it
    expected in UTC. Thirty-two days before the first hours of a month lands on the last hours of the month before
    it, so on a database set to IST the invoice was grouped into December while the test asked about November. It
    failed for roughly five hours a day and passed the rest of the time. The test now uses the middle of the
    previous month, which has no such edge, and the assertion still checks that money is counted in the month it
    happened.
26. **FIXED - the month a payment counts in depended on the database's timezone.** `date_trunc("month", ...)` was
    evaluated in the session timezone, so the same deployment reported the same invoice in December or January
    depending on how Postgres was configured, and a shop had no way to know which it would get.

    **What established products do.** Stripe's financial reports now generate in the account's time zone by
    default, with UTC selectable per session, and Stripe's own help page warns that mixing a UTC period with a
    local-timezone period loses transactions at the boundary
    (https://support.stripe.com/questions/time-zone-customization-changes-to-reports). HubSpot has an account-level
    time zone that localises analytics date and time information
    (https://knowledge.hubspot.com/account-management/change-your-language-and-region-settings). Xero produces
    reports from the organisation's financial settings (https://central.xero.com). Salesforce carries a default
    time zone on the organisation and on each user (https://help.salesforce.com/articleView?id=000386323).

    **The shape built.** `tenants.timezone`, an IANA name, defaulting to Asia/Kolkata on the same reasoning as
    `tenants.currency` defaulting to INR: a signup may name its own and this is what it gets otherwise. A UTC
    default would have put every workspace this product launches with five and a half hours out at every month
    boundary, silently. Existing workspaces are backfilled to Asia/Kolkata (migration `0109`), an admin can change
    it in Settings, and every report period is grouped with `date_trunc('month', ts AT TIME ZONE workspace_zone)`
    rather than in whatever the session happens to be.

    **What changes for existing workspaces.** Any invoice or payment in the first five and a half hours of a UTC
    month now counts in the next local month, which is the month the shop's own books are kept in. That is the
    point of the change, and it is recorded here so it is not a surprise on a report.

    **Tests.** `tests/integration/test_a_month_starts_where_the_workspace_is.py` (5): 23:30 UTC on 31 December is
    January in Kolkata and still December in a UTC workspace; 23:30 UTC on 30 June is July in London, which is on
    BST then; 02:00 UTC on 1 March is still February in New York; and a misspelt zone is refused by name. Two of
    the boundary tests fail when the grouping goes back to the session's timezone.

## Companies (`app/services/company_service.py`)

27. **DELIBERATE - a merged firm is not offered and a duplicate domain is refused by name.** The list filters
    `deleted_at IS NULL`, because a firm folded into another is not one a person can act on, and creating a second
    record on the same domain is refused with the existing company's name.

## Deals (`app/services/deal_service.py`, `deal_stages.py`)

28. **DELIBERATE - a workspace with no stages is a sentence, not a null.** "This workspace has no stages yet, so a
    deal has nowhere to go", and a deal created without a stage lands in the default one.

## Custom fields and saved views

29. **DELIBERATE - both are closed vocabularies.** A custom field's type comes from a list the validator has a
    branch for, and a type nobody taught it to check is refused rather than stored; a wrong value is refused with
    the field's own label. A saved view can only hold filters the screen can send, and the screen and the API read
    the same table for what is allowed.

## Files and exports

30. **DELIBERATE - a file whose bytes have gone says so.** Another workspace's id and a row whose bytes are
    missing are two different sentences, because they need two different answers.
31. **DELIBERATE - a filter that arrives in the wrong shape is read correctly.** An export filter sent as a bare
    string where the service expects a list is wrapped into a one-item list rather than read one character at a
    time - which is the exact "a list where an object was expected" case, already handled.

## Inventory (`app/services/inventory_service.py`)

32. **DELIBERATE - a stock move retries a lock rather than failing.** `retry_on_db_lock` wraps the atomic adjust, so
    two people taking stock at the same moment does not lose one of the moves.

## Mailboxes, unsubscribe, WhatsApp templates

33. **DELIBERATE - an OAuth state that is unknown, another workspace's, expired or spent is refused the same way**,
    and a rotated refresh token replaces the old one instead of being kept alongside it.
34. **DELIBERATE - an unknown unsubscribe token answers 404 with a sentence**, on the page and on the one-click
    POST alike.
35. **DELIBERATE - only a draft or rejected WhatsApp template can be submitted**, and the status comes back from
    the provider rather than being assumed.

## GST (`app/services/gst.py`)

36. **DELIBERATE - a GSTIN is checked by length, state prefix and check digit**, and each refusal names what is
    wrong with it rather than saying "invalid".

## Platform console (`app/services/platform_console.py`)

37. **DELIBERATE - every look is written down.** The owner, the workspace and the action are recorded in the same
    transaction as the read, so a console action that failed leaves no access record claiming it happened and a
    successful one cannot be denied.

## People who leave (`authentication/router.py`, `models/chat.py`, `models/task.py`)

38. **DELIBERATE - work keeps its row and loses its owner.** Conversations, tasks, leads and deals carry
    `ondelete="SET NULL"` on their owner, so a person leaving turns their work into unassigned work rather than
    deleting it or leaving a name that no longer exists. The inbox then says "Unassigned", the leads list says
    unowned and can filter for it, and the audit trail keeps the person's email.

## Quotes, credit notes, receivables

39. **DELIBERATE - a quote converts once and an expired one says so.** A second conversion is refused by the
    service, not by a check on the screen.
40. **DELIBERATE - a credit larger than what is owed is refused with the amount that is left.** A draft invoice is
    refused by name ("edit the draft instead of crediting it") and a voided one says there is nothing left to
    credit.
41. **DELIBERATE - an invoice with no due date is aged from its issue date**, and from its creation when even that
    is missing, so nothing in receivables is silently excluded.

## Inbox and messaging

42. **DELIBERATE - a conversation cannot be handed to somebody who cannot answer.** Assigning checks the target
    is in this workspace (another workspace's id answers as not found) and refuses a viewer with a sentence.
43. **DELIBERATE - a conversation whose contact was deleted keeps its messages.** The contact foreign key is
    `SET NULL`, so the thread still opens on the customer's number instead of disappearing with the record.

## Evidence (`app/api/evidence.py`)

44. **DELIBERATE - a lead that is not in this workspace is a 404 with a sentence**, and a visit nobody has been
    identified from is not a person and does not appear in the list of who opened a page.

## Analytics (`app/api/analytics.py`, `reports/service_report.py`)

45. **DELIBERATE - no figure divides by an empty set.** The dashboard's counts read `scalar() or 0`, the sentiment
    mix and the response-time report return empty lists rather than raising, and the screens that turn them into a
    percentage guard a zero denominator (`Campaigns` progress, `DealsKPI` average deal size).

## Tags (`app/services/tags.py`)

46. **DELIBERATE - deleting a label removes it from every record carrying it**, and detaching checks the record
    first so a stranger's id is not confirmed by a 204.

## Screens

47. **DELIBERATE - every list screen has an empty, loading and error state** through the shared `ListState`, which
    is why an empty workspace shows a sentence rather than a blank table.

## What this audit covered, and what it did not

Covered: every backend module that creates, assigns, sends, bills or reports, read route by route and service by
service against the three questions, plus the list screens. Where a module was right, the reason is written down
above so the next person does not have to re-derive it.

Not covered, and named so nobody assumes otherwise:

- **The frontend beyond list states.** Permission-dependent controls, keyboard and screen-reader behaviour, and
  what a viewer sees on each screen were not swept.
- **Concurrency and load.** Two people acting at once was checked only where the code already had a lock or a
  retry (inventory, round robin, invoice serials); it was not tested systematically.
- **External providers.** Nothing was exercised against Meta, Resend, a payment provider or a mailbox provider.
  The refusals for a missing credential were read, not run.
- **Migration safety on a large table.** The timezone backfill sets a constant on every row, which is cheap, but
  no migration in this audit was timed against production-sized data.


22. **DELIBERATE - the inbox guards an empty list.** Auto-select only runs when there is at least one
    conversation, and a notification's thread id is checked against the list the person can actually see.
23. **DELIBERATE - the import screen cannot run an empty file.** The button is disabled at `rows.length === 0`.

---

**Count so far: 47 items - 7 fixed, 40 deliberate, 0 open.**

Every module that creates, assigns, sends, bills or reports has now been read. The sections above say what the
audit covered and, more importantly, what it did not.
