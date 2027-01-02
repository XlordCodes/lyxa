# Build queue

## The installable app - branch `the-installable-app`

Syed's ceiling for mobile, built as he described it: installable with an icon, opens without the
browser's bars, and keeps the shell so a poor connection is not a blank page. No offline queueing, no
sync, no native app.

**A manifest** (`public/manifest.webmanifest`): name, short name, `display: standalone`, start at `/`,
a theme colour matching the product's accent, and three icons - 192, 512, and a maskable 512 so a phone
that crops to a circle does not cut the mark. The icons are drawn from the accent colour rather than
borrowed, so nothing here depends on a brand asset that does not exist yet.

**A service worker** (`public/sw.js`) with two rules and one refusal. A page load goes to the network
first and falls back to the cached shell, so a person always sees current data when they can. A static
asset is cache-first and added as it is fetched, so a second visit does not need the network for the same
file. And the API is never answered from the cache: an invoice list from yesterday is worse than an
error that says the connection is gone, and nothing a person writes is cached or replayed. The cache
name carries a version, so a deploy drops last month's shell instead of serving it.

**Registered in production only** (`src/main.tsx`): in development a worker would serve yesterday's
shell over today's code and make every change look like it did not apply.

**Proved served, not merely present**, in `src/pwa.test.ts`: the test serves the same directory the build
copies to the web root and fetches the manifest and the worker the way a browser does, checks the content
types, that every icon the manifest names answers 200, that the page links the manifest and names a theme
colour, and that the entry point registers the worker only in production. Proved red twice: removing the
manifest link from the page fails it, and letting the API be cached fails it.

**Confirmed in the build**: `npm run build` emits `dist/manifest.webmanifest`, `dist/sw.js` and
`dist/icons/`, so what is served is what the tests asked for.


## Leads go round the people - branch `leads-go-round-the-people`

Syed's answer on teams was narrower than the word suggests, and this builds exactly what he asked for:
the distribution, not a team object. A new lead is given to the next person in the workspace instead of
to whoever created it; a workspace setting switches that off; reassigning afterwards already worked and
is untouched. There is no team, no second owner on a record, and nothing that groups people.

**Last-picked, not a position.** `tenants.round_robin_leads` (on by default) and
`tenants.round_robin_last_user_id` (migration `0107`). The next person is the first with a higher id than
the one picked last, wrapping to the first. A position would mean somebody else the moment a person joins
or leaves; a person id keeps the rotation honest through both.

**Serialised on purpose.** `next_owner` locks the workspace row before choosing, so two leads arriving at
the same moment cannot read the same "last picked" and both go to one person - which is the single
failure a round robin exists to prevent. The people are read with the workspace named in the query.

**Where it lives:** `app/services/round_robin.py`, called from `LeadService.create_lead` so every path
that creates a lead gets the rotation, not just the route. Off, or with nobody to pick, the lead stays
with its creator. The setting is on `PATCH /v1/api/tenants/{id}` (admin only) and comes back in the
workspace payload, so Settings can show it.

**The order of the two decisions.** The requested owner is proved real and in the workspace first, and
the rotation is asked only after that. The gate caught this: rotating first quietly replaced an owner the
caller had named, including an invalid one, and turned a refusal into a successful write to somebody else
- two existing tests (`test_invalid_owner_assignment`, `test_cross_tenant_owner_assignment`) said so.

**Proved red:** with the setting ignored, the "switched off" test fails; with the rotation replaced by
"always the first person", the rotation test fails. A third mutation - dropping the workspace filter from
the people query - does *not* fail, and that is worth recording rather than hiding: row level security
already confines that query to the calling workspace, so the filter is defence in depth and the test
proves the boundary end to end rather than proving that one line.

**The switch** is on the lead capture card in Settings, beside the revisit bell: "Give new leads to the next
person", reading the workspace's setting and writing it back through the workspace route. Its own test
proves the button posts `round_robin_leads: false` to `/tenants/{id}`, and proved red when the click was
made to do nothing.


## The rest of the list, decided - branch `the-rest-of-the-list`

Syed's decisions on 31 Dec, recorded here so nothing gets re-proposed from memory. Five of the six are
decisions rather than work; the first was meant to be a cut and turned out to have nothing to cut.

**1. Calendar connect: cut.** There is no calendar connect in the product to comment out. The gap table
below has always said so ("missing ... `ingest/calendar` takes events; there is no way to connect a
calendar or offer a booking link"), and the code agrees: no OAuth client, no `GOOGLE_*` setting, no route
that starts a calendar sign-in, no screen that offers one. What exists is the ingest key's calendar feed
(`POST /ingest/calendar`, the URL field in `src/components/settings/IngestKeys.tsx`), which pulls events
from an ICS URL that needs no third party and is a different feature from connecting a calendar. It is
left alone: cutting a working ingest path on the assumption that it was what he meant would stop events
arriving for anyone using it, silently. If he wants the feed gone as well, that is a one-line answer and
a separate cut.

**2. E-invoicing and the IRN: dropped, not deferred.** The reason matters more than the decision, because
it is the argument that will come back. His question was whether other CRMs do it, and the answer is no:
the accounting products do. Zoho Books is itself a GST Suvidha Provider, and ClearTax and Tally do the
same; a CRM hands the invoice to accounting software rather than filing with the IRN itself. So this is
not a gap in this product relative to its peers, it is the line between a CRM and a book of accounts.

**3. Public API: deferred indefinitely**, until a customer asks for it.

**4. Field-level permissions: deferred**, until a customer asks for it.

**5. Teams and territories: on hold, not deferred.** Syed thinks it already exists, because every record
carries an owner and can be assigned to any person. Main has asked whether he means grouping people into
teams, a team-level view and round-robin distribution. Nothing starts until that answer comes back.

**6. Mobile: a PWA is on the table**, meaning a manifest, a service worker and an installable app with no
real offline, not a native app. Not started; it waits on a yes.


## The backend job's budget - branch `the-backend-budget`

CI on `66002f0` came back `cancelled`, which was the backend job's own twenty-minute limit, not a
failure: pytest was still running when the job was terminated. The last five runs of that job took
16m07s, 16m15s, 19m53s, 19m47s and 18m34s, so it was finishing inside twenty minutes by a minute or
less, and one slow runner was all it took. Syed's call: raise it to thirty with the reason written
beside it, because a gate that fails one run in three for being a minute over teaches everybody to
ignore red.

**The real fix is splitting the suite**, and it is recorded here rather than done: 2716 tests and
growing, in one job. Backend unit, backend integration and the guard files as their own job would make
a red run fast to read and keep each job well inside any budget. Raise the limit again only as a
stopgap.


## The launch config list - branch `the-launch-config-list`

Not a product change: the settings a deployment has to get right, written down where a deploy will
find them. `.env.example` documented 15 of the 64 settings the app reads; it now documents all 64, in
the order a deployment needs them, each with its default and one line on what goes wrong when it is
unset. `docs/launch-config.md` is the one page: what to set before the doors open, what fails loudly,
what fails quietly, and what waits for launch.

**The six that break a launch quietly**, which is why the list exists: `PUBLIC_BASE_URL` (every link
in every email points at localhost), `RESEND_API_KEY` (every email suppressed), `DEFAULT_SENDER_EMAIL`
(verification mail from Resend's shared test sender, which only delivers to the account owner), the
three AI price and budget settings (every call recorded at cost 0, no ceiling), `INGEST_EMAIL_DOMAIN`
(ingest addresses on a domain nobody routes), and the sending-domain pair (platform email refused
until the domain is real).

**The sending-domain variable is `PLATFORM_SENDING_DOMAIN`**, with `PLATFORM_SENDING_DOMAIN_VERIFIED`
beside it. There was no rename of the variable: `09ca1d5` introduced it with the default
`send.northstar.app`, and `addd3b9` changed only the default to `send.lyxa.app`.

Read at main `99855a2`, against the earlier check at `9522a90`. New since then: `OWNER_DATABASE_URL`
(the console's own connection) and the six `MS_GRAPH_*` settings (a mailbox sign-in needs a Microsoft
registration; nothing at startup says so).


## Support is a window, not an ability - slice 4 of the platform console, branch `support-is-a-window`

The console's last approved slice, and the only one that reads a customer's actual data. Main set four
constraints before this was built, and the shape follows them rather than working around them.

**Read only.** Nothing in the console writes, sends or deletes anything in a workspace. There is no
route that acts as the workspace, and the support page has no control that changes anything - looking is
the whole of the power. Anything a customer needs fixed is a separate power with its own decision.

**A reason, typed, before the window opens.** `platform_support_sessions` (migration `0106`) keeps who,
which workspace, why, when it opened and when it shuts. The reason is required by the service, not just
the form, and the access-log row (`support_view`) is written in the same transaction.

**A window, not a key.** The server sets an expiry - thirty minutes - and a view whose window has run
out answers 403 with the same refusal as one that never existed, so a forgotten tab stops being a key.
The owner can shut it early; the row stays.

**Unreachable from a customer session.** Both routes depend on `require_owner`, so a normal session gets
403, and the tests prove it the way slice 1 proved the door: the customer session tries to open a window
and no row is written.

**The view itself** is the workspace as its own people would recognise it: name, plan, currency, whether
it is closed and why, last activity, its people with their roles, and counts of what it holds. Every
query names the workspace explicitly, because the console's connection ignores the tenant policy - that
filter is the difference between one customer's numbers and the deployment's.

**Proved red first**, three ways: without the tenant filter on the people query, another workspace's
admin appears in this one's view; without the access record, the "written down" assertion fails; without
the expiry check, the test that a run-out window answers nothing fails. Six backend tests and two
frontend tests; the page lives at `/platform/businesses/:id`, linked from each business in the list.


## A workspace can be closed, and opened again - slice 3 of the platform console, branch `a-workspace-can-be-closed`

The console's first action on a customer. Suspending changes nothing about the workspace's data - every
row stays - and closes the door: nobody inside it can use the product until it is reinstated. Two
nullable columns on `tenants` (migration `0105`), `suspended_at` and `suspended_reason`, rather than a
status column, because "suspended" is a fact with a time and a reason and a status invites a third value
nobody has defined.

**Where the door closes.** In `get_current_user`, which every ordinary route depends on, so there is no
second door to remember to close. The console does not go through it: `require_owner` now asks
`get_current_console_user`, which resolves the session and skips the workspace check. An owner whose own
workspace was suspended still reaches the console, because the console is where a workspace gets
reopened - closing the console's door would be the worst bug this slice could ship.

**Reinstate is in the same slice** although Syed's list names only suspend. A console whose one
irreversible action is closing a customer's account is a console nobody should be given; both routes
write their access-log row (`suspend`, `reinstate`) in the same transaction as the change.

**Proved red first**, in `tests/integration/test_a_suspended_workspace_is_closed.py`: with the workspace
check removed from `get_current_user`, the test that requires a suspended workspace's own admin to be
refused fails; with `require_owner` pointed back at `get_current_user`, the test that requires the owner
to reach the console from their own suspended workspace fails. Five tests: a normal session refused, the
door closing and the record written, the owner still reaching the console, a 404 for a workspace that
does not exist, and a refused suspend writing nothing.

Next in this slice: the console page's own control for it (a suspend/reinstate action per business, with
the reason), then the gate and harness.


The state of the build, kept here so it does not depend on any one stretch remembering it.

Three rules. This file is updated in the same commit as the work it describes, never in a follow-up,
so the file and the code cannot disagree. An item leaves only when it is fixed and verified, or when
it is dropped with the reason written down - nothing leaves for being old. A stretch that lands
nothing still gets a line saying what it attempted and why it did not land.

Newest first. "Verified" means the test that was red before the fix, or the command and the number it
printed.

## The console lists the businesses, and writes down every look - slice 2, branch `the-console-lists`

Slice 2 of the console Syed approved: the list of businesses with plan, seats and last activity, and
the console's own record of an owner having looked.

**One session for both.** The rows and the record of reading them both come from `get_owner_db` -
the console's connection, the only one allowed to read across businesses - and they commit together,
so the list that was shown and the list that was written down cannot come apart. That connection
cannot see a row another connection has not committed, which is why the tests that assert the list
seed committed rows rather than relying on the test transaction.

**What a row carries** is what the product already knows, so the console cannot drift from the
product: the plan from the same catalogue the billing screen reads, the seats from the same count
that refuses an invitation, and last activity from the newest row in that business's own audit
trail. `platform_access_log` (migration `0104`) is append-only by habit: owner, business, action,
when.

**What the gate caught, and what changed because of it.** The first gate run on `2c507d5` was red,
19 tests, in four places, all of them the same mistake seen from different sides: the access log
carried a nullable column called `tenant_id`, so the row level security guards read it as a
workspace's own table - demanding a tenant policy it must not have and a NOT NULL tenant it cannot
have, because listing is not one business. The column is now `subject_tenant_id` (this row is not a
business's data, it is the console's record *about* one), the table carries a `console_only` policy
that admits only the bypass session, and the expected schema was refreshed from the migration. The
other two: the app-role conversion list had the file in the wrong dict, and the page's own test used
the old product name in its fixture, which the copy guard reads like any other text a person sees.

**What the harness caught.** Two things the gate cannot see. The screens phase reads every route
`App.tsx` declares and fails on one with no screen behind it, and `/platform` was a route with no
screen - it has one now, and the right one: a customer's session must land on the console's refusal,
because the owner's view needs the flag the harness does not have and must not be able to fake. The
second is the browser's own 403 in the console log for that request, which the walker counts as a
failure: the console answers a customer with 403 by design, so that one screen names the error it
expects in the screen table, rather than the handler being loosened for every screen.

**Proved red first:** the four backend tests in `tests/integration/test_the_console_lists_workspaces.py`
- a normal session refused, an owner seeing every business with plan and usage, the list written
down, and a refused list writing nothing - with the access-record write removed, the "written down"
test fails; with the door swapped for plain authentication, the refusals fail. Two frontend tests in
`src/platform-console.test.tsx`: the page lists what the route answered, and says plainly when the
account is refused instead of showing an empty list that reads like a deployment with no customers.
The page lives at `/platform`, its own path behind the same login, and the copy guard made it say
"business" rather than "workspace" - the product's own voice rule.

Next: suspend (slice 3), then the support view that shows a business as its own people see it
(slice 4), which is where the access record gains its second action.

## The console's own door - slice 1 of the platform console, branch `the-consoles-own-door`

Syed approved the console on 30 Dec. The shape he approved, and the shape built: same app,
same login, the console at its own address path (`/v1/api/platform`), the owner flag a row in
its own table, and the cross-workspace reads on their own connection. This slice is the door
and nothing behind it.

**The flag is not a role.** A role lives inside one workspace and is granted by that
workspace's admin, so a role-based flag would let any customer's admin read every other
customer. `platform_owners` names a user, has no tenant column and no RLS policy (the same as
`tenants` itself), and no route creates a row - an operator with database access writes one,
which is the point. `app/core/owners.py` asks that table and never looks at `role_name`; the
test that a workspace role *called* owner is refused is the one that would catch a regression
here.

**Its own connection.** `owner_engine` is a separate pool, built from `OWNER_DATABASE_URL`
when a deployment sets one and from the same database otherwise, and `OwnerSessionLocal` is
the only session that opens a transaction with `app.current_tenant = 'bypass'`. The app's
`SessionLocal` cannot inherit that: it is a separate factory with its own listener, so a
normal request has no path to the bypass. `get_owner_db()` yields those sessions, and only the
console routes depend on it.

**The door is proved, not assumed.** Six tests in
`tests/integration/test_the_console_has_its_own_door.py`: no session is 401; an admin, a
member and a viewer are 403; a workspace role named owner is 403; an owner row gets 200; and
the console's session is bound to its own engine and opens with the bypass while a session
from the app's factory does not. Red proof: swapping `require_owner` for plain authentication
fails the three refusal tests and both route-permission guards.

**The matrix covers it.** `require_owner` is registered in the route-permission test's role
dependencies, so a console route added without it fails that guard, and the generated
`docs/role-matrix.md` lists the console route with its door.

Next slices, in order: the workspace list with plan, usage and last activity; suspend; and the
support view that shows a workspace as its own people see it - with every workspace an owner
opens written down, because reading a customer's data has to be answerable afterwards.

## Signup had nothing in front of it - branch `signup-asks-a-human`

`POST /v1/api/auth/register` makes a workspace from nothing and needs no session to reach it,
so it is the one route a script can call without limit. It had no limit, no challenge and no
rate: a loop could create workspaces as fast as the database would take them, and every one of
them is a row, a tenant, a role set and a legal receipt. This is the something in front of it.

**The challenge.** `GET /v1/api/auth/captcha` issues a small sum, and the answer is kept on the
server for five minutes against an unguessable id - the id carries nothing, so there is nothing
in it to decode. `POST /register` now requires `captcha_id` and `captcha_answer` and verifies
them **before the legal check and before any row is written**, so a refused signup leaves no user,
no workspace and no receipt behind. A challenge is taken out of the store before it is compared,
which makes it worth one attempt whether the answer was right, wrong or empty: a challenge that
survived a wrong answer would be a free retry.

**The database, not the cache.** The first cut kept challenges in Redis and answered 503 when the
cache was missing - and hosted CI showed what that costs: the harness job runs without a cache, so
signup was simply unavailable there, which is a worse failure than the abuse it guards against. The
challenge is a row in `signup_challenges` now (migration `0102`), so signup works whenever the
database does. Single use is the database's job: the same UPDATE that reads the answer back marks
the row used, and it only matches a row that is unused and still in date, so a wrong answer, an
expired one and a second try all leave the challenge spent.

**The screen.** The register form asks for a challenge when it opens, shows the question above
the button, sends the answer with the form, and asks for a fresh question after a refusal,
because the one on screen is spent. The button stays disabled until there is a question and an
answer. A body that is not a challenge - no id, no question - is treated as no challenge, which
the accessibility check caught: an empty question left the field with an empty label, and axe
called it critical.

Hosted CI then caught something the gate could not, and it was mine from the screens branch: the
GST card sat above the invoice table and read `summary.by_rate` without checking it was there, so a
body it did not expect - a list where a summary was asked for - threw and blanked the whole Finance
page, taking four invoice-action tests with it. The card now treats anything that is not a summary
as nothing to show, and the stages card and the activity feed got the same guard, because they read
lists the same way. A test holds it: a body that is not a summary leaves the heading standing and
the table below untouched.

The route-permission guard caught the new endpoint on the first gate: every route has to declare
a role, and this one is public for the same reason register is - the person has no session yet. It
is on `PUBLIC_ROUTES` with that reason written next to it, and it hands out a question and keeps
the answer, so it reveals nothing and grants nothing.

Six backend tests in `tests/integration/test_signup_asks_a_human.py` - including an expired
challenge, which fails when the expiry clause is dropped from that UPDATE - and two frontend in
`src/signup-captcha.test.tsx`, all proved red first: with the route's verification bypassed the
wrong-answer, one-attempt and unknown-challenge tests fail; with the page sending an empty
challenge the two frontend tests fail on the arguments and on the fresh question. The other
signup tests - auth, security, legal acceptance, currency - keep passing through a client fixture
that answers the arithmetic for them, so a test that is not about the captcha does not have to do
it by hand; the captcha tests send their own answers, and one drives the route with no captcha at
all through the raw transport.

## Three screens that had routes and no screen - branch `three-screens-with-no-door`

The capability pass kept saying the same thing in different words: the API could do it and
nobody could see it. Three cases, each a finished feature with no door:

**The board's stages.** `GET /v1/api/stages` answers any role and `POST`, `PATCH` and `DELETE`
answer an admin, and there was no screen for any of it - a workspace that wanted "Awaiting PO"
between proposal and won had no way to add it, and a workspace that renamed a stage had no way to
see the name it chose except on the board itself. `src/components/settings/PipelineStagesCard.tsx`
now sits in Settings' Business tab: the list for everybody, and add, rename and remove only for an
admin, because that is what the routes answer. A member sees the board and no buttons.

**Output tax.** `GET /v1/api/finance/gst/summary` sums the invoice lines by rate and by
CGST/SGST against IGST - what a return is filled from - and nothing called it, so the figures were
reachable only by hand-writing a query. `src/components/finance/GstSummaryCard.tsx` is on the
Finance page above the receivables board: a period (this month, last month), the totals, the split
by rate, and a plain sentence when the period holds no invoices rather than a table of zeros that
reads like tax that came to nothing. It adds nothing up itself; every figure is the server's.

**Captured activity.** `GET /v1/api/audit/activity` is `require_viewer` - the reader's own events
plus the high-signal ones from colleagues - and it was the reason the whole audit page was
admin-only: the page only knew how to show the log, which is `require_admin`. The page now has two
tabs, Changes (the log, an admin's) and Activity (the feed, everybody's), and the Audit trail row in
the sidebar opens to every role with it. The screen offers exactly what the routes answer.

Verified red first, and red by mutation rather than by being new: each screen's test was run against
a deliberately broken version and failed for the reason it exists - the GST card with its empty
period branch removed showed a table of zeros, the stages card with its role check forced open gave
a member the Add and Rename buttons, and the audit page with its log check forced open gave a member
the Changes tab. Two tests per screen in `src/gst-summary.test.tsx`, `src/pipeline-stages.test.tsx`
and `src/audit-activity.test.tsx`, plus the audit-trail case in `src/nav-roles.test.tsx` flipped to
"every role reaches the page". Frontend suite 11 of these green, and lint clean, which cost a
round: the GST card read the transport's own error words instead of the server's sentence and the
guard caught it.

## The menu was gated on a role that does not exist - branch `a-menu-that-knows-the-roles`

The sidebar wrapped Finance, Reports, Quotes, Inventory, Campaigns, Templates and the audit
trail in `RoleGuard allowedRoles={['admin', 'manager']}`. This product has three roles - admin,
member, viewer - and "manager" has never been one of them. A guard that names a role nobody
holds is not a restriction, it is a lockout: a rep saw none of those screens, while the API
answered every one of them, because finance, quotes, inventory, campaigns and templates read
with `require_viewer` and write with `require_member`. The same fictional names were doing the
same damage inside pages: `Contacts` gated "New Contact" on `['admin', 'manager', 'staff']` and
`Finance` gated "Create Invoice" and "Record payment" on `['admin', 'manager']`, so the people
whose job is to press those buttons could not see them.

Fixed by writing the roles down once, in `src/lib/roles.ts` - `WRITERS` (admin, member),
`ADMINS` (admin), `EVERYONE` (any role), each with the backend's `require_*` it mirrors - and
using those sets everywhere a guard used to spell a list by hand. The sidebar's rows moved into
`src/components/layout/nav.tsx` as one list carrying, per row, the roles the API lets read that
screen and the module it belongs to; the desktop rail and the narrow-screen drawer now render
that one list instead of two hand-written copies that could drift. An unknown role name, which
an older workspace can still hold, is treated as a reader rather than as nobody, because
`require_viewer` accepts any role.

One place the API was the one that was wrong, and it was fixed there rather than papered over:
`GET /reports`, `GET /reports/datasets` and `GET /reports/{id}/export` all depended on
`require_member`, while every other read route in the product depends on `require_viewer`. A report
over invoices shows nothing a viewer cannot already open one invoice at a time, so those three now
answer `require_viewer` - reading and downloading a report are reads, and only saving and deleting
it are not. Running a report was `POST /reports/{id}/run`, and the role matrix reads a POST as a
change, which it was right to do: a read had been dressed as a write. It is `GET
/reports/{id}/rows` now, so a viewer runs and downloads the same report the matrix lets them read. The Reports row is open to every role with them. That was
a decision rather than a menu fix, so it was asked for and taken before the row moved.

The audit trail stays admin-only, and that is the API too: `GET /audit/logs` is `require_admin`.
`GET /audit/activity` is `require_viewer`, so when the captured-activity screen lands the row
opens to everyone and the log tab stays an admin's.

Verified red first: five tests in `src/nav-roles.test.tsx` - a member sees every operations
screen the API opens, a viewer sees all of them too now that the report reads answer
`require_viewer`, the audit trail is an admin's, a module the workspace lacks is not offered, and
no guard anywhere names a role outside the three. The last one scans the source, so the next guard written from memory fails here. All
five failed before the change and pass after; re-mutating a row back to admin-only and a page
guard back to "manager" fails four of them, which is the red proof recorded here. The backend side
is one more test in `tests/integration/test_a_report_is_a_saved_definition.py`: a viewer reads a
report - list, run, export - and is refused a save and a delete. It failed with 403 against the
old guard and passes now.

## The billing screen advertised an AI allowance no route enforced - branch `the-allowance-the-routes-count`

The billing screen told a workspace on Scale it had 1,000 AI answers a day. Nothing
enforced that number. `app/services/ai_quota.py` counts one deployment setting,
`AI_DAILY_REQUEST_QUOTA`, default 200, for every workspace whatever plan it is on, and the
per-plan figures in `app/services/plans.py` (50 / 200 / 1,000) were read by nothing but the
screen. So a Scale workspace was promised five times what the routes would give it, and a
Starter workspace was told 50 while the counter would happily let it run to 200. A screen
that names a limit the route refuses is worse than no number: the person has to discover the
real one by being refused.

Fixed by making the screen report the number the counter uses. `BillingOut.ai_calls_per_day`
now comes from `ai_quota.daily_limit()` - the same function the AI routes call - so the two
cannot drift, and `PlanOut` no longer carries a ceiling of its own. The plan card reads that
one number and says "No limit" when the deployment sets 0. Scale's feature list no longer
promises "Higher AI ceiling", which no plan could deliver.

Nothing was reduced: the enforced limit is still the deployment setting at 200, exactly what
it was before this change. The per-plan figures are recorded here for the pricing decision -
Starter 50, Growth 200, Scale 1,000 - and when plans are real the limiter reads the plan and
the screen keeps reporting whatever the limiter reads. One resolver, not two.

Verified red first: three backend tests in
`tests/integration/test_the_billing_screen_and_the_counter_agree.py` (the screen's number is
the enforced one; a refusal names the number the screen showed; no plan entry carries a
ceiling) and two frontend tests in `src/plan-card-ai-allowance.test.tsx` (the workspace number
wins over a plan's stale one; 0 reads "No limit"). All five failed before the change - the
backend ones with `KeyError: 'ai_calls_per_day'` and an assertion that the plan payload still
had one, the frontend ones on the number and on "No limit" - and all five pass after. Backend
suite 2683 to 2686.

## The day's allowance on the campaigns screen, and a held row that can go again - branch `a-campaigns-pay-the-day`

Two things, one rule: the day's allowance belongs to whoever will send, and a message
the per-minute limit stopped can be sent without rebuilding the campaign.

**The campaigns screen was the door the cap was not watching.** `SEND_DAILY_QUOTA` exists
because a number that suddenly sends far more than usual is the one asset here that cannot
be recovered by trying again. The old bulk route reserved the allowance before it wrote
anything; `CampaignService.create` - the only way a person builds a campaign now - wrote
its rows straight to the table. A thousand-message day could queue ten thousand from that
screen. The other half is the release: a run gives back the part of the day its unsent
messages held, and it did so whether or not anything had been reserved, so a campaign built
here made the day's count drift *down* every time it held or failed a row - the number the
cap is enforced against.

Fixed: the campaign reserves the messages it will attempt (not the rows it writes - a
recipient skipped for consent never reaches the provider), before the write, and gives the
reservation back if the write fails. A run gives back what never left, now including a row
skipped during the run: it was reserved at creation and never sent, so its part of the day
comes back with the rest.

**A held row could only be re-sent by rebuilding the campaign**, which messages everybody
else a second time. `POST /v1/api/campaigns/{id}/resend-held` puts the held rows back in
the queue, and the campaign report offers it next to the count. Three rules, each the answer
to a way this goes wrong:

- **It does not touch a skipped row.** Skipped is "no marketing consent" or a
  personalisation with a hole in it. A second press is not consent, so only rows whose state
  is `held` move.
- **It does not take the day for granted.** The stopped messages were given back when the
  campaign finished, so they are reserved again before a row moves; a day with no room
  refuses with the sentence every other door uses and every row stays as it was.
- **It does not leave a row queued with nothing to run it.** A broker that will not take
  the job puts each row back to `held` with the reason it carried, returns the allowance,
  and answers 503 saying nothing was re-sent.

Four backend tests and three frontend ones, each proved red by mutation rather than by
being new: dropping the reservation fails the refused-campaign and the reserves-only-what-
it-attempts tests; dropping `skipped_this_run` fails the skip-during-the-run test; widening
the re-queue filter to skipped and failed fails the consent test; deleting the undo fails
the broker-down test; removing the screen's "still sending" guard, or posting to a route
that is not the campaign's, fails its own test. Backend suite 2524 to 2535.

## Not now: the free route for Gmail customers

Not next, and not started. Syed ruled out Google's review and its annual lab assessment, so Gmail cannot be
read through a provider connection; this is the route that needs no provider approval, and he wants it
remembered for later rather than built.

- **What it is.** Forwarding into an inbound address the product owns, plus Reply-To on CRM-sent mail so a
  customer's reply comes back to us instead of to the person who pressed send.
- **What it costs.** Nothing. No review, no assessment, no per-year fee.
- **What it cannot do.** It only catches what somebody forwards, so a mailbox's history is not in the
  product unless it is forwarded in; and Microsoft 365 tenants block external forwarding by default, which
  means the setup step for those customers is a change their own admin has to make.

## Documents on the contact - branch `documents-on-the-contact`

Table stake 6, part two: the drawer now lists the documents filed against this customer, with a download for
each and a way to unfile one, and an "Add a document" control that uploads through `/files` and then files
the id against the contact. The two steps are the deal screen's two steps, so a file still enters this
product in one place, where the type comes from the bytes and the size is capped.

A list of names with no download would be a record that says "there is a signed order" and then leaves
somebody hunting for it, which is worse than not filing it at all - so each row carries a download and the
empty state says there are none rather than showing an empty space.

Three frontend tests: the list with sizes, a download and a remove control per row, and the empty state.
Frontend checks clean: tsc, eslint at zero warnings, 176 vitest tests, copy-check, api-payloads, and the
action inventory at 472 controls.

## A record carries files - branch `records-carry-files`

Table stake 6 of 6, first slice. The finding: deals already carry documents through their own link table,
and a customer did not - the other place a document belongs (a signed order, an ID, a tax certificate) had
nowhere to put it. `record_attachments` is a link, not a second copy: the bytes stay in `stored_files`, and
the same file filed against a contact and against a company is one set of bytes.

Three rules, each the answer to a way this goes wrong:
- **The record and the file must both be this workspace's.** A stranger's contact, a stranger's file and a
  made-up id answer the same 404 with the same words. Proved red by removing the record's tenant check: the
  test then sees 200 where it expects 404.
- **One link per record and file.** Attaching the same document twice would show it twice and deleting one
  link would leave the other. Proved red by removing the duplicate check.
- **Unfiling does not delete the file.** Another record may carry the same document, so the bytes stay.

Six routes over one service: attach, list and unfile, for contacts and for companies. Uploading stays where
it was (`POST /v1/api/files`, which takes the type from the bytes and caps the size). Five tests, two proved
red; the tenant sweep has bodies for the two attach routes. Migration `0093` verified up, down and up on a
scratch database with RLS forced.

Still to come in this stake: the screen, and the download link from the record rather than from the file id.

## The price book screen - branch `the-price-book-screen`

Table stake 5, part three: `/price-book` lists what the workspace sells with the price, the rate in basis
points, the code, the unit and the HSN code, and offers to add or remove an item. The row has to say the
numbers, not just the name: a price book whose rows hide the price cannot be checked against what a customer
was quoted, which is the only reason it exists. An item with no code shows its price and rate and invents
neither.

The price is sent as a string rather than a number, because money in this product is a decimal everywhere
else and a float on the way in is a price that rounds.

Two frontend tests, one for what a row says and one for the remove control, plus an entry in the harness
click-through. Frontend checks clean: tsc, eslint at zero warnings, 173 vitest tests, copy-check,
api-payloads, and the action inventory at 470 controls with nothing reaching an unserved endpoint.

That completes table stake 5. Next: table stake 6, attachments on contacts and companies.

## Invoices read the book - branch `invoices-read-the-book`

Table stake 5, part two. The finding: a quote line could be priced from the workspace's price book, and an
invoice line could not - so the same service was priced from the book on the offer and typed by hand on the
document that asks for money. An invoice line that names a book item now takes the book's price, tax rate,
unit and HSN code, and `invoice_items.price_book_item_id` records which item priced it (SET NULL, so a
removed item leaves the line reading as what it was priced at).

Two things were worth getting right rather than convenient:
- **One resolver, two documents.** `price_book.resolve` returns the book's values for a line and refuses a
  line that disagrees; the quote mutates its line in place from it and the invoice rebuilds its named tuple
  from it. The refusal text and the status are the same on both: a price disagreement is 422 whichever
  document it appears on, while the invoice issuer's own refusals stay 400. The status belongs with the
  fact, not with which route noticed it.
- **A line needs its code and unit from somewhere.** `hsn_sac` and `unit` became optional on the request
  model, because the book carries them; a line with neither a book item nor its own code is refused with a
  sentence saying so. Making them optional without that check would have let an invoice issue without the
  details Rule 46 requires.

Three new tests, one proved red first (the invoice ignoring the book), plus the six from the previous slice
still passing. Migration `0092` verified up, down and up on a scratch database.

Still to come in this stake: the screen for the book. Then attachments on contacts and companies.

## The price book - branch `the-price-book`

Table stake 5 of 6, first slice. The finding: a quote line's price was a number somebody typed, with
nothing tying it to anything, so the same service was a different number on the next quote and nothing
noticed. This adds the workspace's own price list - name, optional code, unit price, tax rate in basis
points, unit and HSN code - and makes a quote line that names an item take the book's price, rate, unit and
code.

The judgement call: a line whose price disagrees with the book is refused with both numbers in the message,
not quietly re-priced. A total that changes without anybody being told is the same failure as a setting that
fails silently, and the person who typed the price would find out from the customer. The caller sends the
line again with the book's price, or changes the book, and either way it is a decision somebody made.

Items are soft-deleted, and `quote_items.price_book_item_id` is SET NULL, so a quote already written keeps
the price it was written at. Another workspace's item, a removed one and one that never existed answer the
same 404.

Six tests, two proved red first: accepting a disagreeing price silently, and not applying the book's tax
rate. The tenant sweep needed an item fixture and a body for the change route. Migration `0091` verified up,
down and up on a scratch database with RLS forced.

Still to come in this stake: invoice lines reading the book, and the screen for the book itself.

## Custom values on the contact - branch `custom-values-on-the-contact`

Table stake 4, part three: the drawer shows the workspace's own fields with this contact's values in them,
and a member edits and saves them through the API that landed two slices ago. Only defined fields appear:
a value under a key nobody defined is a string somebody typed under a name they guessed, and offering it
back as a field would make that guess look official. A refused value names the field, because the API
refuses the whole payload when one value does not fit and the form has to say which one to fix.

Two frontend tests, one for a defined field showing its value and one for an undefined key staying out of
the form. Frontend checks clean: tsc, eslint at zero warnings, 171 vitest tests, copy-check, api-payloads.

That completes table stake 4 except for company records, which share the same API and the same component
with a different entity.

## The field editor - branch `the-field-editor`

Table stake 4, part two: the screen. `/custom-fields` lists the workspace's definitions per record type,
says what each one holds - key, type, and a select's choices - and offers to add one or remove one. A
definition list that showed only labels would leave a person unable to tell a select from a text box, or to
see which choices it will accept, which is the whole reason the definition exists.

Two frontend tests, one for what a field says about itself and one for the remove control, and an entry in
the harness click-through so the route is checked rather than assumed. Frontend checks clean: tsc, eslint at
zero warnings, 169 vitest tests, copy-check, api-payloads.

Not in this slice, and next: showing a record's custom values on the contact page and editing them there.
The API for it landed in the previous slice (`PUT /v1/api/custom-fields/values/{entity}/{id}`).

## Custom fields - branch `custom-fields`, first slice

Table stake 4 of 6, part one: the definitions. Contacts and companies already carry a `custom_fields`
JSON column, and that is where values stay - it is what the lists, the exports and the segment builder
already read. What was missing was the other half: which keys exist, what each one holds, and what a
valid value looks like. Without it a key is a guess and a value is a string of unknown shape, and two
spellings of one field become two fields.

A definition names a record type, a key (lower-case identifier, unique per record type among the live
definitions), a label, a type from a closed list - text, number, date, boolean, select - and for a select
its choices. `PUT /v1/api/custom-fields/values/{entity}/{id}` checks a payload against those definitions
and merges into the record's own column: every value is checked before any is stored, so a payload with one
bad field stores nothing, and a refusal names the field and the reason rather than saying "invalid value".
A partial update merges rather than replaces, because a form showing three fields must not delete the
fourth. Deleting a definition soft-deletes it and leaves the values on the records that carry them.

Nine tests, two proved red first: removing the type check lets a number field hold text and a select take a
value outside its choices, and replacing instead of merging drops the field the update did not mention. The
tenant sweep needed a definition fixture and a body for the values route, and it caught a real thing: an
unknown record type answered 422 where a missing record answered 404, which tells a stranger which ids are
real. Both answer 404 now, with the same words.

Still to come in this stake: the frontend - the field editor, and the values on a contact's page.

## The mailbox screen - branch `the-mailbox-screen`

The last person-facing piece of table stake 3: `/mailboxes` lists the workspace's connected mailboxes, says
whether each one still works, and offers to read one now or disconnect it. A connection whose grant was
revoked stays in the list with the provider's words on it, because a mailbox that silently stops syncing is
the failure the screen exists for - the same shape as a setting that fails silently.

Two frontend tests, one for the reason a broken connection shows and one for the read-it-again button, and
a check in the harness's click-through, which proves the route renders the page's own words - it is not a
person looking at the page. The pixels of this screen and of the duplicates pair are both still owed. The connect
button starts the provider sign-in and leaves the browser for it; the callback lands on the API, not here.

## Mail on the contact timeline - branch `mail-on-the-timeline`

Table stake 3, part three: the sync. A connected mailbox is read and each message becomes an activity -
channel "email", the provider's conversation id as the thread key, the provider's message id under this
mailbox as the external id, which is what makes a second sync a no-op rather than a duplicate. A message
whose sender matches a contact by address lands on that contact, case-insensitively; one that matches
nobody is kept with no contact on it, because losing a customer's mail because the address was typed
differently is worse than an activity somebody can attach later.

No new table: `activities` already carries channel, direction, occurred_at, subject, body, participants,
thread key, external id and contact, and a timeline is one list of what happened with a customer whatever
carried it. A second table would have been the same rows under another name.

A mailbox whose grant is gone answers 409 and puts the reason on the connection, so the screen can say a
mailbox needs signing in rather than showing one that looks connected. Four tests, two of them proved red
first: removing the dedupe duplicates on the second sync, and removing the contact match loses the link.

## Microsoft Graph sign-in - MERGED as `812c97d`

Table stake 3, part two. The provider sits behind an interface with two implementations: `GraphProvider`,
which talks to Microsoft, and `FakeProvider`, which answers from a fixture. Everything worth testing is
then testable, because only the HTTP request itself needs Microsoft: the state parameter, the code
exchange, token storage and encryption, the refresh path including rotation, an expired token refreshed
before a read, and a refusal landing on the connection as a state a screen can show.

Gate 2443 passed, harness green, merge_check OK, all on tree `d02b46b2`; the merge commit's tree was
re-verified as identical before pushing.

The state is the security of the callback: a row in `mailbox_oauth_states`, stored as a sha256 hash, tied
to its workspace, good for fifteen minutes and spent on first use. A replay and a ticket that never
existed answer the same 400, and the code is not exchanged twice.

What this branch cost, and it is the honest part: four gate runs. The first red was mine - a composite
index that existed only in the migration and two property setters with no docstrings. Then the diagnosis
that mattered: the refresh route called `provider_registry()` directly instead of taking it as a
dependency, so the fake a test swaps in never applied and the route used the real Graph client, which
reached Microsoft and came back with `AADSTS9002313`. The refresh token was never missing; the fake was a
stranger to the route. The third red was the tenant sweep and the provider class's docstrings. And two
commits were made on local `main` by mistake because the branch was never checked out after the previous
merge - nothing reached remote main, and the lesson is that a push target is not a checkout: assert the
branch before committing.

Pre-launch prerequisite for Syed, at pre-launch and not before:
1. Register an app in Entra (Microsoft Entra ID) and take its client id and client secret.
2. Add the redirect URI the CRM will serve, and set `MS_GRAPH_CLIENT_ID`, `MS_GRAPH_CLIENT_SECRET` and
   `MS_GRAPH_REDIRECT_URI` in the deployment.
3. Decide whether to request publisher verification: unverified apps show a consent warning to the person
   signing in, which is a support cost rather than a blocker.
Gmail is out, by Syed's decision (28 Dec): reading a Gmail inbox needs Google's review plus an annual
accredited-lab assessment he will not pay for. This is a decision, not a question left open - do not
reopen it as "pending".

Still to come in this stake: the sync worker that calls `fetch_messages` and maps a message onto a
contact's timeline, and a screen that shows a connection's status and `last_error`.

## A mailbox can be connected - branch `a-mailbox-can-be-connected`

Table stake 3 of 6, first slice: the connection itself, not the sync. A workspace records its own mail
account - provider, address, encrypted access and refresh tokens, granted scopes, status, last sync - and
disconnects it. Reading the list is any role's; connecting and disconnecting are an admin's, because
handing the workspace's key to a provider is a workspace credential the way the sending keys are. No
response model in the file has a field for a token, and a test proves the plaintext appears in no body
and that the stored column is the Fernet token, not the secret. A second connection to the same address
is refused 409, because one mailbox connected twice would sync twice.

Not in this slice, and deliberately: provider sign-in, the sync worker, and threads on the contact
timeline. The row is what those three will hang off.

Merged as `82997ea` (gate 2429 passed, harness green, merge_check OK, all on tree `a4b71bf4`).

Provider order, decided from research rather than preference:
1. Microsoft Graph connect and read is what ships next. Mail.Read delegated needs no assessment and no
   fee; a work tenant may need one admin-consent click, a personal Outlook account needs nothing.
2. **Gmail is out, by Syed's decision on 28 December.** Reading a Gmail inbox needs a restricted scope,
   which means Google's review plus an annual accredited-lab assessment - hundreds to thousands of dollars
   a year, paid to the lab - and the under-100-user exemption is worded for people you know personally, so
   it cannot serve paying customers. He will not pay it, so Microsoft Graph is the only mailbox
   integration. The earlier commit message on `812c97d` says "deferred" because that was the state of the
   question then; the question is now answered, and this file is the live record.
3. A Gmail customer will not see mail on the timeline through a provider connection. Whether the free route
   - forwarding into an inbound address we own plus Reply-To on CRM-sent mail - is built is Syed's
   decision and he has been asked; it is not to be built until he answers.
4. No IMAP. Outlook has killed basic auth, and the Gmail app-password route would mean holding a
   customer's password.

## Duplicate detection and merge - MERGED as `69307c8`

Table stake 2 of 6 is on main. Contacts and companies: candidates with the reason each pair is on the
list, a merge that moves every referencing row before it marks the loser and leaves the loser as a
pointer rather than a hole, the lists and counts and segments leaving a merged record out, a link to a
merged record opening the survivor (chain followed, cycle stopped, writes refused 409 naming the
survivor), the id-parity sweep across every by-id route, and `pages/Duplicates.tsx` for the screen.

Gate 2417 passed, harness green, merge_check OK, all on tree `308f0294`; the merge commit's tree was
re-verified as identical. This entry is a follow-up commit rather than part of the merge, for the same
reason as last time: the merge had to land the exact tree both gates certified.

Cost, honestly: five gate runs and three harness runs on this branch, and every single finding was
mine, not the product's - a 400-vs-404 that leaked nothing but broke a security test, two missing model
indexes, a stale role matrix, a payload check that could not resolve a URL built from a variable, an
audit row whose commit was in the caller, bare-dict responses, f-string SQL, and a screen with no check
in the harness. The gate is worth its fourteen minutes; the lesson is to run it earlier in a branch
rather than after the screen.

Next: see the "Open" table at the top of this file. The three items that stood here are done - the deals
board has been looked at at both widths and driven by a harness phase, the allowance flake was the gate's
shared Redis and each slice has its own now, and mailbox connect and threads landed as 3a-3d.

## Duplicate detection and merge, 27 Dec - branch history (kept for the record)

Table stake 2 of 6. The product refused a duplicate it saw at the door and had nothing to say about
the ones already inside, which is how importing the same list twice leaves two of everyone.

On the branch: `contacts.deleted_at` / `merged_into_id` and the same pair on companies (migration 0087,
verified up and down on a scratch database); `app/services/record_merge.py` with candidates that carry
the reason a pair is on the list, and a merge that moves every referencing table before it marks the
loser, so a failure leaves both records as they were; `GET /v1/api/contacts/duplicates`,
`POST /v1/api/contacts/merge`, and the same two for companies; the list, its count, segment membership,
the follow-up queue and the companies list all leave a merged record out; the merge clears the contacts
cache, because the list is cached for a minute and a screen that keeps showing a folded-away record
reads as the merge not having happened.

Seven tests, proved red on the code before them (all five of the contact ones fail: no route).

`41049f8`, Syed's call on the by-id route: a link to a merged contact opens the survivor, the chain is
followed to the end (the survivor of one merge can be the loser of a later one), a cycle stops the walk
instead of spinning, and a write to a merged id is refused 409 naming the survivor. The body carries
`merged_from_id` so the screen can say "merged into this record".

The screen is `pages/Duplicates.tsx`: contacts and companies, each pair side by side with the reason it
is on the list, "Keep this one" per side, and the merge reporting what moved. Two frontend tests, and
the red proof is the honest kind for a new screen - without the page the test file cannot import, so it
runs no tests at all. Frontend suite 165 passed, tsc and eslint clean.

Still to do before a PR: gate, harness, merge_check; and a look at the screen.

## Configurable pipeline stages - MERGED as `c26314d`

Table stake 1 of 6 is on main. The six stages are rows (`deal_stages`), seeded by an `AFTER INSERT ON
tenants` trigger so a workspace cannot exist without a board, with `is_won`/`is_closed` on the row. Every
reader and writer moved in the same change: board queries, the service, reports, the importer, the
assistant's tools and context, exports. `/v1/api/stages` lets an admin add, rename, reorder, mark won or
closed, and remove a column, refused while deals stand in it and naming the count. The board draws the
workspace's own columns; a card groups by `stage_id`; a drag PATCHes `stage_id`.

Gate: 2304 passed, tree `7a8d0270`. Harness: green on the same tree. merge_check: OK.

This entry is a follow-up commit rather than part of the merge, and the reason is the gate itself: the
merge had to land the exact tree both gates certified, so a doc edit inside the merge commit would have
made the certified tree a tree that never ran.

Next, in this order:
1. `test_two_campaigns_cannot_spend_the_same_allowance` failed once inside the gate (`599 == 600`) and
   passes alone. The fixture is right - it uses a fresh workspace and clears its own counter before and
   after - so the collision is across chunks, not across tests: the quota key is namespaced by tenant id
   only, tenant ids are per-database sequences, and the gate's chunks each get a database while sharing
   one redis. Two chunks can therefore hold the same tenant id and the same counter. Either the chunks
   take a redis database index each, or the counter is namespaced by more than the tenant. Not fixed
   here because it touches the gate script and needs a gate run to prove, and a green gate is worth more
   than a guess.
2. The deals board at 640: looked at 1440, not yet at 640.
3. Table stake 2 of 6: duplicate detection and merge for contacts and companies.

## Configurable pipeline stages, 27 Dec - branch history (kept for the record)

Table stake 1 of 6. The six stages were spelled four times and fixed by a CHECK constraint; they are
rows now (`deal_stages`), seeded with the six for every workspace, with `is_won`/`is_closed` carrying
what the tuples spelled. One resolver, `app/services/deal_stages.py`.

Landed on the branch: the table and migration with RLS, backfill by name, a downgrade that maps a
custom name back to won/lost/new (and says so - a documented one-way door, agreed with Syed); the
service, repo, API, reports, importer, assistant tools and assistant context reading rows; signup
seeding; the board's own CRUD at `/v1/api/stages` (list for anyone, add/rename/reorder/remove for an
admin, a removal refused with the deal count while deals stand in it).

`6169b6e` moved every fixture that named a stage by its old string to `tests/stages.py:stage_id_for`.
Deals/stage/pipeline slice: 132 passed, 0 failed.

Six new tests in `test_a_workspace_names_its_stages.py`, proved red on the code before them (all six
404 without the routes) and green with it: the board is the workspace's own six; a rename keeps its
deals and every read follows; a deal moves into a stage the workspace invented; a stage holding deals
cannot be removed and the refusal names the count; an empty stage can; a viewer cannot rename.

Three behaviours changed deliberately, each with the reason at the test that asserts it: an unknown
stage name on a PATCH answers 409 listing the board's stages instead of a 422 from a fixed enum; a
reopen whose trail names a stage the workspace no longer has falls back to the first open column
instead of the hardcoded word "negotiation"; an imported deal that arrives already won records its
close out of the stage it was created in rather than claiming it passed through "new".

The board draws the workspace's stages now: `useDealStages` fetches them, the columns are the rows the
workspace has (colours follow position, not a word), a card groups by `stage_id`, a drag PATCHes
`stage_id`, and a column the workspace marked closed asks the close question instead of moving the
card. The New deal dialog offers only open stages. Two frontend tests, proved red by stashing the page,
the hook and the types: the board names a renamed and an invented stage, and does not draw the six
words the product used to hardcode. Frontend suite 163 passed, `tsc -b` and `eslint --max-warnings 0`
clean.

`176877b`: the tenant sweep grew a stage_id resource and a body for the rename route, and found a real
leak - a stranger's delete of a real stage id answered 400 while an id that never existed answered
404, which tells a stranger which ids are real. Both answer 404 now. Sweep 350 passed.
`docs/role-matrix.md` regenerated; push.sh could not do it because it runs the matrix test and that
test was failing on the same missing fixture.

`7e63b68`, from the gate's first run: `stages_for` seeded a workspace with no stages, so a read could
write, and under row level security a session reading another workspace's board was refused mid-read.
Seeding moved to where a workspace is created - signup, the migration, and the test factory - and the
board's fixtures seed a board. Also: a tool call naming a stage the workspace does not have raises
ToolError with the names it does have, rather than answering "no deals".

The gate's second run found the rest of the class: twenty test files build a Tenant by hand, so those
workspaces had no board at all. The invariant is about workspaces, not about the paths somebody
updated, so it moved to the database: an `AFTER INSERT ON tenants` trigger seeds the six rows
(SECURITY DEFINER, `ON CONFLICT DO NOTHING`), and the application-code seeding came out. Verified on a
scratch database: insert a tenant, six rows appear; `downgrade -1` drops the trigger; `upgrade head`
puts it back.

Still to do before a PR: gate (clean), harness, merge_check.

## Configurable pipeline stages, 27 Dec - earlier note

Table stake 1 of 6. The six stages were spelled four times and fixed by a CHECK constraint; they are
rows now (`deal_stages`), seeded with the six for every workspace, with `is_won`/`is_closed` carrying
what the tuples spelled. One resolver, `app/services/deal_stages.py`.

Landed on the branch (`2720ba7`): the table and migration with RLS, backfill by name, downgrade that
maps a custom name back to won/lost/new; the service, repo, API, reports, importer, assistant tools and
assistant context reading rows; signup seeding; `stages_for` seeding a workspace that has none.

**Not green, so not merged.** 54 failed / 21 errors on `pytest -k "deal or stage or pipeline"`:
16 fail because a fixture constructs `Deal(stage="new")` and `Deal.stage` is now a read-only property
over the row; 18 on `stage_id` NOT NULL for the same reason. Those fixtures move to `stage_id` next.
Two product bugs found by that run and fixed in it: the import audit wrote a name variable that no
longer existed (`NameError`), and `deal_stages` had no RLS policy - a new tenant table with isolation
off, which the RLS sweep caught.

Still to do before a PR: fixtures to `stage_id`, stage CRUD routes (refuse a delete naming the deal
count), the frontend board rendering the workspace's own stages, `api-payloads.json` and
`expected_schema.sql` regenerated, then gate and harness.

## The capability pass, 27 Dec (a reading of main at `c13a3c6`, not a count of the old checklist)

The old checklist File returns SOURCE_NOT_AVAILABLE, so this was rebuilt from the product: 231 routes in
`crm_backend/ops/all_routes.txt`, the models in `crm_backend/app/models`, and the screens in
`crm_frontend/src/pages`. The 20 Dec numbers (102 checks, 44 built / 20 partly / 38 missing, table stakes
38 of 83) are a frame, not a truth: a lot of what was "missing" then has since been built - quotes to
invoice, dunning, pay links, recurring invoices, saved views, lead capture, automations.

What is missing or half-built, by area. **TS** = table stakes, a business refuses to buy without it.
PB = partly built, the storage or the route exists and the use of it does not.

| Item | State | One line |
| --- | --- | --- |
| Configurable pipeline stages | **TS**, missing | `Deal.stage` is a fixed string set; a business whose process is not ours cannot model it |
| Duplicate detection and merge for contacts and companies | **TS**, missing | importing the same list twice makes two of everyone, and the list stops being trustworthy |
| Custom field definitions and the screen to manage them | **TS**, PB | `custom_fields` JSON exists on the contact; nothing lets a workspace define a field |
| Mailbox connect (Microsoft Graph only - Gmail is out by Syed's decision) and threads on the contact timeline | **built**: `82997ea`, `812c97d`, `e5763c1`, `774d869` | email was outbound plus an inbound webhook; the customer's replies now land on the timeline |
| Price book on quote and invoice lines | **TS**, PB | inventory products exist, but lines carry free text - no `product_id`, so picking a product cannot fill a price |
| Attachments on contacts and companies | **TS**, missing | deals have them; the contract that belongs to the account has nowhere to go |
| Bulk actions on contacts | PB | leads have bulk assign/update/delete; contacts have export and single delete |
| Tags or labels on contacts and deals | missing | the cheapest way to group a list without building segments |
| Calendar connect and meeting booking | missing | `ingest/calendar` takes events; there is no way to connect a calendar or offer a booking link |
| E-invoice (IRN) for Indian GST | missing | above the turnover threshold this becomes a legal requirement; below it, it is not |
| Customer portal for invoices and payments | missing | a pay link exists; history and documents for the customer do not |
| Multi-currency on quotes and deals | PB | invoices carry a currency; quotes and deals do not |
| Credit notes | missing | void exists, which is not the same document for a GST filer |
| Public REST API and customer API keys | missing | `ingest-keys` is inbound only; nothing lets a customer's other systems read or write |
| Teams, territories, round-robin assignment | missing | one owner per record, no team object |
| Field-level permissions | missing | role-level only |
| Custom report builder | missing | the KPI and sales-summary routes are fixed reports |
| Sales targets against actuals | missing | the weighted forecast exists; a target to compare it to does not |
| Email sequences | PB | automations can send; there is no drip with stops and exits |
| Mobile app or offline | missing | the layout adapts; nothing installs |

Twenty items, six of them table stakes. The rest of the old thirty-eight is accounted for by what has been
built since, which is why the old number should not be quoted as current.

**The three to build first, in order:**
1. **Configurable pipeline stages.** Every demo starts on the board. A business whose stages are not ours
   cannot use the product at all, and it is a settings screen plus a stage table - the smallest change that
   makes the deals module usable by somebody else's process.
2. **Duplicate detection and merge.** Importing a list is the first thing a new workspace does, and
   duplicates make the contact list untrustworthy on day one. It unblocks the import path being safe to
   recommend.
3. **Mailbox connect, read-only first.** The biggest "is this a real CRM" question, and the read-only half
   reuses the thread and consent plumbing that is already there. Sending from the workspace's own mailbox is
   already built; reading the replies is what is missing.

## Bulk actions on contacts - branch `a-selection-of-contacts`

The second of the fourteen. The finding: the leads screens have had bulk actions for a
while and contacts had export and a single delete, so a list that came out of an import had
to be worked through one row at a time - which is the work an import exists to avoid.

Three routes: hand a selection to one person, put one label on a selection, and delete a
selection. Three rules, and the first is the one the rest hangs on:

- **A selection is all or nothing.** Any id that is not a live contact in this workspace and
  nothing is applied, with the same 404 a made-up id gets. Skipping the stranger and
  changing the rest would let a caller learn which ids are real by watching what changed.
- **Assigning is the bulk edit that makes sense.** Changing one field across twenty records
  is a data-entry accident waiting to happen; handing twenty customers to a colleague is
  what a person actually does to a selection.
- **A delete refuses before it deletes.** A customer with deals in the pipeline or a live
  invoice schedule cannot be deleted one at a time, so it cannot be deleted in a selection
  either, and the refusal names them - "one of these twenty" is not an answer somebody can
  act on. Deleting then does what a single delete does: a lead is detached and an invoice
  keeps the name it was issued under.

Bulk delete asks for the password again, because one request that removes a list is the
shape a stolen session would use.

Seven tests, proved red by removing the blockers check (the refusal test then deletes a
customer who has deals). The tenant sweep took the three routes with an empty selection, so
it reaches the handler and changes nothing.

**The selection, on the table** (second slice, same branch). A checkbox on every row and in the
header, on the table and in the stacked list below md, so a phone is not the screen where a
selection is impossible. When anything is ticked a bar appears above the list: how many are
selected, and three actions - assign to me, add a tag, delete. The delete asks for the password
the same way the single delete does, because one request that removes a list is the shape a
stolen session would use, and the server's own refusal (which names the customers whose deals
or schedules block it) is shown as it comes.

Assign is "assign to me" on purpose: there is no team object yet, and the person picker belongs
with teams and territories, which are parked. Four frontend tests, proved red by dropping the
password header from the bulk delete. The target-size guard caught the checkboxes at 16px, so
each carries the 24px tap area the rest of the product uses.

That finishes this item.

## Tags on contacts and deals - branch `a-label-on-a-record`

The first of the fourteen, backend half. The finding: a segment is a rule the server
evaluates, and a tag is a decision somebody made about one record - "the people I met at
the trade fair" is not a rule anything can evaluate. Only the first existed, so every
grouping meant building a segment first.

Two tables. `tags` is the label in a workspace, unique on the lowercased name, so
"Chennai" and "chennai" are one tag rather than two a person cannot tell apart. `tag_links`
is one tag on one record, unique on the pair, so attaching twice is the same fact instead
of two rows that make the count wrong. RLS forced on both, and `record_id` is not a foreign
key because one column points at contacts and at deals - the service checks the record is in
the workspace before it writes.

Eight routes: the workspace's labels with their counts, create, delete, and the tags on a
contact or a deal - read, put on, take off, for each. The status belongs with the fact, not
with the route: a name that cannot be a label is 400 wherever it is typed, and a record that
is not this workspace's is 404 with the same words a made-up id gets.

**The tenant sweep found two real bugs in the first draft, which is what it is for.** The
read and the detach did not check the record at all: a stranger's contact id answered 200
with an empty list and 204 on a detach. Both now check the record first, and the sweep
passes. Proved red the other way too: matching the name case-sensitively fails the
one-name-one-tag test.

Eight tests; the sweep's fixtures grew a tag and two bodies. Suite 2547 to 2555.

**The screen, and the filter the labels are for** (second slice, same branch). A chip on the
contact drawer and on the deal, with a box to add one that suggests the labels the workspace
already uses, so the second person to tag something picks the word the first one picked. The
contacts list gets a select beside its search that narrows the list to one label - on the
server, for the same reason the search is: filtering the loaded page answers "the matches
among the first 25", which reads as "the matches". The total follows the filter, because a
total of 40 beside a list of 3 is the header that makes somebody distrust the screen.

Three frontend tests and two backend ones: the chips, adding, removing, the filtered list, and
a stranger's label id filtering nothing rather than everything. Proved red by posting the add
to the workspace's labels instead of the record's. The action inventory caught the first draft
of the component: a path assembled from a variable has nothing for it to read, so the paths are
literal now.

That finishes this item.

## The fourteen nice-to-haves, in the order I would put them - proposed, not decided

The capability pass lists twenty items, six of them table stakes. Six of the table stakes are
built (stages, duplicates, price book, attachments, custom fields, mailbox), which leaves
fourteen that are not table stakes. This is the order I would build them in, and why. It is
a proposal for Syed to reorder or refuse; nothing here has been started.

The reasoning is one line per item, but the order follows three rules: cheap things that
change how somebody uses the product every day come first, money-correctness comes before
new surfaces, and platform work that touches every record comes last, because it is the
most expensive to get wrong and the least visible.

| # | Item | State | Cost | What it unblocks |
| --- | --- | --- | --- | --- |
| 1 | Tags or labels on contacts and deals | missing | small: a link table, a filter, a chip | the cheapest grouping there is; today every grouping needs a segment built first |
| 2 | Bulk actions on contacts | PB | small: the leads bulk routes already exist to copy | acting on a list instead of one row at a time, which is what an import produces |
| 3 | Multi-currency on quotes and deals | PB | small: the invoice already carries the rule, two documents do not | a quote in the wrong currency is a money error the customer sees |
| 4 | Credit notes | missing | medium: a document type, its numbering, its effect on the invoice | a return or a correction for a GST filer; void is not the same document |
| 5 | Sales targets against actuals | missing | medium: a table, a comparison, a screen | the forecast exists; a target to measure it against does not |
| 6 | Customer portal for invoices and payments | missing | medium-high: an outside surface with its own access rules | a pay link exists; the customer's history and documents do not |
| 7 | Email sequences | PB | medium: automations can send, a drip needs stops and exits | follow-up that happens without somebody remembering |
| 8 | Calendar connect and meeting booking | missing | high: OAuth per provider plus booking links | `ingest/calendar` takes events; nothing connects a calendar or offers a time |
| 9 | E-invoice (IRN) for Indian GST | missing | high: a provider integration and a compliance surface | a legal requirement above the turnover threshold, and nothing below it |
| 10 | Custom report builder | missing | high: a query surface over every model | the fixed reports answer the common questions; the odd one has no answer |
| 11 | Teams, territories, round-robin assignment | missing | high: a team object that ownership everywhere has to respect | one owner per record, and no way to share a queue |
| 12 | Field-level permissions | missing | high: a permission check on every read and write | role-level only; some fields are for managers |
| 13 | Public REST API and customer API keys | missing | high: a versioned surface, keys, rate limits, documentation | `ingest-keys` is inbound only; a customer's other systems cannot read or write |
| 14 | Mobile app or offline | missing | very high: a second client and a sync story | the layout adapts; nothing installs |

Two things I would say out loud when this goes to Syed. Items 3 and 4 are the ones where
being wrong costs money rather than time, so they belong above the interesting ones. And
items 11 to 14 are the four I would expect to be refused or deferred: each is a platform
decision with a real ongoing cost, and none of them is what makes the next workspace able
to use the product.

## Open

## A service container is not a step - branch `a-ci-steps-knows-a-container`

The first real run of the step check failed the PDF job, and it was right to. Every one of
the seven declared steps ran and passed; the check also found a step it did not know:
`8e0e589e9c4f4857be331168fecc80ff`. That is a service container - the postgres the job
needs - which GitHub reports in a job's steps context under a hashed id of its own. The
frontend job, which has no services, passed cleanly.

So the check refused to pass on something it did not understand, which is the right way to
be wrong: a check that waves through what it cannot name is the check this work exists to
replace. The fix is to say what that entry is, and a test now feeds the script the exact
context the PDF job produced.

Proved by the run itself: `52438060322`, PDF job `162213952269`, step 10 "Every declared
step ran" failure, with the seven real steps above it green. Recorded because the next
person to see a red PDF job should know it was this and not the renderer.

## A CI job proves what it declares - branch `a-ci-proves-what-it-declares`

The finding, from this week: the PDF job's refusal-to-start check sat behind a build
step, so for weeks the badge was red for a reason that had nothing to do with the check
it exists for, and a green badge would have said nothing about whether the later steps
ran at all. A job reports the steps that ran. It says nothing about the ones that did
not, and the ways a step stops running are all quiet: it is deleted in a refactor, its
`if:` stops matching, or an earlier step fails and it is never reached.

Two halves, and the second is the one that can fail:

- **`crm_backend/ops/ci-steps.json` declares each job's steps in order.** Every step in
  the workflow carries that id, and each job's last step runs
  `ops/ci_steps.py check --job <job> --steps '${{ toJSON(steps) }}'` with
  `if: always()`, so a step that is missing, renamed, moved, added without saying so, or
  skipped fails the job by name - including a job that stopped early, which otherwise
  goes red for its own reason and hides the rest.
- **The workflow also runs weekly, on the clock.** A workflow that only runs on a push
  stops proving anything when pushes stop: an image that is no longer pullable, a secret
  that expired, a service that changed under it. Weekly rather than daily, because this
  is a heartbeat and a daily run of a twenty-minute job is noise nobody reads.

Eight tests, proved red by mutation: removing a step's id from the workflow fails the
order test; making the check report nothing fails all four of its own tests; dropping the
schedule fails its test. The runtime half is proved in the only place it can be - the CI
run on the merge, where the check step has to run and pass in GitHub's own environment.

## The open table is clear - what is left is the CI guard

Every row in Open is now either fixed with the proof beside it or was stale when it was
checked against the code. The next piece of work is the one Syed approved on 29 Dec: a
scheduled weekly run of the CI workflow on main, and a check that the workflow's declared
step list is what actually runs, so a job cannot quietly stop exercising its later steps.
Built on branch `a-ci-proves-what-it-declares`; see the entry above.


| Item | State | Why, or what is next |
| --- | --- | --- |
| A test's committed rows outlive the test | Fixed and verified, `24d9054` | The gate gives each slice its own database (conftest provisions `<base>_r<pid>_<ts>` per pytest process, and the gate runs one pytest per slice), so the hole is inside a slice: `committing_client` commits for real, and its rows stayed behind for the rest of the run. A test that reads across tenants then passes alone and fails in the gate, which is what happened to the gst test. Two fixtures committed for real - `committing_client` and `app_role_client`'s owner session - and neither cleaned up. Both now delete the rows of every workspace created above a high-water mark. The experiment passed: the gst test reads unscoped and the gate is green on 2282 tests, so the database really does hold nothing another test committed. The cleanup also exposed a hidden dependency: the invite tests named `role_id=1`, which existed only because an earlier test left it behind. Known limit, tolerable for now: a committing test that writes into a workspace that already existed is not cleaned up, and no test does that today; it would show up as a leftover row in a slice, which is exactly what the gst test is watching for |
| The per-process test databases are never dropped | Fixed in this commit | Same class as the orphaned gate databases, and a faster leak: one full migrated schema per pytest process, `<base>_r<pid>_<unix-ts>`. The same sweep now covers them with the same rule and the same floor - no state directory, so age is the only question, and the age is in the name. Six on this box were already past the floor when it was written |
| The frontend/backend contract seam: nothing compares what the frontend sends with what the backend accepts | Fixed in this commit, with a known limit | Routes are covered by the inventory script and field names only against mocks on both sides, so a rename keeps both suites green and 422s in production. Preferred shape is request and response types generated from the backend's own OpenAPI schema and used by the frontend client, so a rename is a build failure. Interim shape if that is too large: take the literal payloads the frontend builds and validate each against the backend's schema for that route. Built as the interim shape, and it holds up better than expected: `crm_frontend/scripts/api-payloads.mjs` reads every `api.<verb>()` call out of the frontend's own source with the TypeScript parser and writes the method, path and object-literal keys to `docs/api-payloads.json`; a pytest validates every one of them against `app.openapi()`. 201 calls, 84 with a body: **46 literal, 4 with a spread, 34 not literal**. So 50 of 84 bodies are checked against the schema today. Proof: renaming `purpose` in the backend's `WhatsAppTemplateSendIn` turned the frontend's SendTemplateDialog payload red, naming the file and the line. The limit is the 34: a body built from a variable or from component state has no keys to compare, and those are exactly what generated types would cover - that is the case for codegen, and it is a separate decision |
| A campaign stuck in `running` | Fixed, branch `a-campaign-says-when-it-moved` | The worker writes `last_progress_at` when it starts and after every batch it claims, so a run that dies leaves a marker behind. The reaper stops a running campaign whose marker is older than `RUNNING_FLOOR` (two hours, far past the longest real send), reading `queued_at` for rows written before the column existed. Only what never left returns to the day. Three tests: a row touched five minutes ago is left alone, a stale one is stopped with the reason and gives back exactly its pending messages, and a markerless row is judged on `queued_at`. Proved red both ways - removing the running half fails the two reap tests, removing the floor fails the leave-alone test | `running` means a worker has it, and nothing records when it last made progress, so a dead worker leaves it looking live for ever. Needs a last-progress column written as messages go out, then the same reaper shape: stop it only when nothing has moved for a floor well past the longest real send, and leave a live one alone |
| A held campaign row cannot be re-sent by hand | Fixed, this branch | From the per-contact throttle fix: a held row kept its reason until the campaign was rebuilt. Now `POST /campaigns/{id}/resend-held` and a button on the campaign report; skipped and failed rows are left alone, the day is reserved again before a row moves, and a broker that refuses puts every row back |
| The campaigns screen never took the day's allowance | Fixed, this branch | The old bulk route reserved it; `CampaignService.create` did not, so the screen a person actually uses could queue past the cap, and the run's release then made the day's count drift down. Reserves what it will attempt, releases what never left |
| The calendar-feed guard still lets the request reach an internal address | Already fixed before this stretch; row was stale | Checked against the code rather than the row: `activity_tasks._fetch` resolves the name once, refuses a name with any non-public answer, and opens the socket to the address it checked - so there is no second lookup for a rebinding host to answer differently. Redirects are refused, the size cap is enforced as the body is read, and the TLS name is still the URL's. Six tests in `tests/integration/test_a_calendar_feed_cannot_be_rebound.py`, fixed in `342f0dc` |
| The billing screen still offers a plan change it cannot make | Already fixed before this stretch; row was stale | `PlanCard.tsx` offers a move only to plans below the current one and prints "Moving up to X needs a payment, and this business cannot take one yet" for the rest, with a comment saying why a button that asks the server for a refusal is worse than no button. Verified by reading the component against the route's 402 in `api/billing.py` |
| `frontend/narrow-layout.test.tsx:43` fires Escape and asserts `onClose` was called | Fixed, this commit | The drawer is now held by a state of its own in the test, and the assertion is that the dialog has left the document - a mock that ignores the close fails it. Proved red by removing the state update: the old shape passed with the drawer still over the page |
| The saved-views hook has no test | Fixed, this commit | `src/saved-views-hook.test.tsx` calls the hook for real: the create posts the entity and the filters the screen is showing, a refusal reaches the person, and a 401 does not (the session gate owns that one). Two mutations proved it bites - dropping `entity` from the body and removing the unauthorized guard each turn one test red |
| Two vacuous tests found by the independent audit | Fixed, this commit - see below | `test_gst_schema.py:62` asserted nothing and `test_public_rate_limit.py:62` treated "no exception" as the assertion |

## Fixed, and how it was verified

| Item | Commit | Verification |
| --- | --- | --- |
| Money was rounded by four spellings of one rule, so a draft could differ from the invoice it became | `6f9216e` | Ten tests red on the pre-fix code, including the draft-versus-issued total itself (draft 10.01, issued 10.02). Suite 2256 to 2271 |
| A recurring invoice's guard row was written after the invoice was committed, so a sweep that died mid-way billed the customer twice | `7c304b8` | Two tests red: the dying sweep left two invoices for one month, and the invoice was written before the date was claimed. Suite 2271 to 2273 |
| The dunning sweep sent the reminder and then wrote the row that stops it being sent again | `6603504` | Four tests red, including the row read at the moment the sender is called (empty before, `claimed` now). Suite 2273 to 2277 |
| A campaign nothing ever started sat at `queued` looking like it was about to send | `9d4159c` | The scheduler dating is the red proof: pre-fix a queued campaign has `queued_at` None and the reaper is blind. Four tests pin the other half - a campaign queued two minutes ago, one a worker has started, and a row from before `queued_at` existed are all left alone. Suite 2277 to 2282 |
| `test_gst_schema.py:62` inserted three invoices and asserted nothing | this commit | Dropped the uniqueness index in the test session's own database: `DID NOT RAISE IntegrityError`, so the assertion has teeth. Reads the serials back and proves they differ across year and workspace, and that the same pair refuses a duplicate |
| `test_public_rate_limit.py:62` asserted only that nothing raised | this commit | Renamed the counter so the patch target no longer exists: `AttributeError` at the patch, so a stale target fails loudly. Now asserts the counter was called four times, that every request was allowed, and that the fail-open is counted where an operator reads it |

## Checked, nothing to correct

- The audit's note that the send-cap fix is credited to `5098beb` and that commit is really the dunning
  claim fix: `5098beb`'s own subject is "send cap: the day's allowance covers every send, not only
  campaigns (#447)". The dunning claim fix is `6603504`. The credit is correct as it stands.
- `a728955` adds only a test (`test_the_production_doors_are_closed.py`) and a ledger row, and the ledger
  row for the production-posture fix says it was closed "in three parts, one of them by a test". No
  application change is claimed for that commit, so there is nothing miscredited.

## The duplicates pair on screen, and the merge asking first - branch `a-merge-asks-first`

The pair had never been rendered. Every screen looked at until now was in its empty state, which is the
one state a list cannot get wrong, so `ops/harness/seed.py` now seeds two contacts that are the same
person written two ways - `+919876543210` and `098765 43210` - and every future harness run has a pair
on the page. Looked at both widths: the reason line ("the same phone number (+919876543210)") sits above
two cards, each with the name, the number as stored, and a "Keep this one" button. Nothing clipped at 640;
the two cards stay side by side there.

What the pixels showed that the tests could not: the merge was one click away with no undo. Two buttons
sit side by side, the records differ only by a phone number's formatting, and a misclick folds the record
that was meant to survive into the one that was meant to go. The page now opens a dialog that names both
records, says what moves, and says the merge cannot be undone from here; only the dialog's own button
posts `/contacts/merge`. Two tests: the pair's button does not post and the dialog names both records, and
closing the dialog without confirming posts nothing. Both proved red against the old handler.

Limit: the dialog was not looked at in a browser. The harness seeds the pair and shoots the list, not the
dialog, so its layout is covered by tests and copy-check only.

## The duplicates reason is a sentence - branch `a-reason-is-a-sentence`

The reason line on the duplicates page arrived from the API as a lowercase fragment with the value in a
parenthesis: "the same phone number (+919876543210)". The page prints the reason as it comes, so the
unfinished line was the API's wording, not the page's. Each reason is now a sentence with a capital, the
value named in plain words and a full stop - "Same phone number: +919876543210.", "Same name: Meera
Textiles." (the stored spelling, not the lowercased key the match was made on) - for contacts and for
companies, and the page joins them with a space instead of a comma. A backend test asserts every reason
starts uppercase, ends with a full stop and has no unclosed bracket; proved red by putting the old strings
back. The frontend fixture moved with them.

## Deals on the board, and the card that said "Lead #null" - branch `a-deal-names-its-customer`

The deals board had only been looked at empty. The harness seed now puts three deals in three columns, so
the board is seen with cards on it on every run. At 640 the columns scroll sideways and each card holds its
name, its customer, its value and its id without clipping.

The empty board was hiding a real defect: a deal with a contact and no lead printed "Lead #null" as its
title, over the customer's own name, because the card fell back to the absent lead id. A repeat order from
an existing customer has no lead - it is the ordinary shape since 0072 - so this was the card for every one
of those. One resolver (`dealCustomer`) now names the lead, else the contact, else `Deal #<id>`, and the
card's second line names whichever side the title did not use, saying "No lead linked" when there is none.
The list row, the close dialog and the delete dialog read the same resolver. A test renders a contact-only
deal and asserts the customer's name is there and the word "null" is not; proved red by putting the old
fallback back.

Still owed: the deals board at 640 with a card dragged between columns, and the close dialog over the board.

## Each gate slice gets its own Redis - branch `a-slice-its-own-redis`

The campaign-allowance test that failed in chunks which had done nothing wrong. The cause was not the
quota code: every counter and rate limit here is keyed by workspace id, and a workspace id is unique inside
one Postgres database, not across them. The gate gives each slice its own database, so workspace 1 exists in
every slice - and while the slices shared Redis db 0, so did workspace 1's send-quota counter, its rate
limits and its idempotency keys.

The fix is one line in `ops/gate.sh`: each slice runs with `REDIS_DB=$i`. Nothing in the product changed,
because nothing in the product was wrong - in a deployment there is one database, so a workspace id is
unique there. The guard is a unit test that reads the gate and refuses a slice without a `REDIS_DB` set to
the slice index; a comment cannot enforce that. Proved red by removing the line.

Proved the setting is honoured end to end by running the send-quota, allowance and daily-cap tests against
Redis db 5: 14 passed.

## The merge dialog, driven in a browser - branch `a-the-dialog-looked-at`

The follow-up this queue kept carrying: the confirm dialog on /duplicates had tests and no eyes. A new
harness phase (`HARNESS_PHASE=duplicates`, `crm_frontend/scripts/duplicates_drive.mjs`) opens /duplicates
with the seeded pair, clicks "Keep this one" with a real pointer, and checks the dialog names both records,
says what moves and says the merge cannot be undone. It then backs out and asserts the pair is still there:
if a merge had fired on the first click, one of the two buttons would be gone.

The driver never confirms a merge. The merge has no undo, and a harness that folded the pair would leave
every later run without the thing it is meant to look at.

Lesson, again: a single phase only works against a stack that is already up. `run_harness.sh` does not
start the API or the frontend; `harness_run.sh start` does. A phase run on a cold box fails with
ERR_CONNECTION_REFUSED in every phase, which is not the phase's fault.

## The deal close dialog, driven - branch `a-the-close-dialog`

The last screen element with tests and no eyes. A new harness phase (`HARNESS_PHASE=deals`,
`crm_frontend/scripts/deals_drive.mjs`) opens the list view, reads the first row's own customer name,
picks the closed "won" stage on it, and checks that the dialog names that customer, names the value, and
says a closed deal cannot be edited. It backs out and asserts the row is still in its stage: it never
closes a deal, because every later run needs this board. Green at 1440 and at 640.

The dialog reads "Harness Deal Chennai closes at ₹95,000.00. A closed deal cannot be edited; reopening it
is its own action, and both are written to the trail." At 640 it sits inside the viewport with both buttons
on screen.

New finding, from the 640 shot, not fixed here: in the list view at 640 the VALUE column is squeezed to a
bare "₹" - the number is not visible at all, and the header reads "V.". The row's action buttons are held
against the right edge and the columns between them give way. A person on a phone cannot see what a deal is
worth in the list. Next item.

Also learned: `harness_run.sh` refuses a dirty tree before it starts, which is the right refusal - a
screenshot of a tree that is not the commit is evidence of nothing.

## A deal row on a phone - MERGED as `947c7cb`

The 640 shot of the deals list showed the value column crushed to a bare rupee sign, then to a clipped
"₹95,00" under the sticky action column. Six columns do not fit in 576 pixels whatever their padding.

Syed's call: on a phone a deal list answers "who and how much", so name, stage and value stay and Closes and
Chance drop out. Done the way the product already handles width - below md the list is a stacked block, the
same breakpoint and shape the contacts table uses, and the table exists from md up. Two false starts are
worth remembering: dropping the two columns and halving padding still left the value clipped, and the first
version of the harness check only asked whether the value cell was on the screen, which a clipped number
passes. The check now reads whichever layout is rendered and fails on a value that is clipped, off screen,
or not an amount at all.

Follow-up still owed: the stacked rows' notes, tasks and delete controls were not pressed in the harness -
only the stage control was driven.

## Next: a campaign that dies mid-send looks live for ever - finding recorded

`bulk_service.reap_stuck_jobs` stops campaigns that were queued and never picked up, and it says in its own
docstring why it leaves `running` alone: "running" means a worker has it, and a reaper that guesses about a
live send turns one stuck row into a partial send. The gap is the worker that dies after the status moved:
nothing writes progress, so a dead send and a slow one look the same, and the row stays `running` with its
allowance still spent.

What it needs, in this order:
1. A `last_progress_at` column on the campaign row, written as messages go out - not per message if that is
   a write per recipient, but often enough that the floor below is meaningful.
2. The reaper extended: stop a `running` campaign only when `last_progress_at` (or `started_at` if it never
   wrote one) is older than a floor well past the longest real send, and leave a live one alone.
3. A test that a dead campaign is stopped after the floor and a slow one is not - the second half is the
   part a naive reaper gets wrong, and it is the half that damages a real customer.
4. The allowance question answered explicitly: a stopped campaign keeps what it already sent, so the give-back
   is only for what never left.

## A campaign that stopped moving - branch `a-campaign-says-when-it-moved`

The item with teeth, built the way the others were. The queued reaper could not see a worker that died after
the status moved: nothing about a running campaign changes, so a dead send and a slow one looked identical
and the row stayed `running` with its allowance spent.

- **The marker.** `bulk_jobs.last_progress_at` (migration `0094`, verified up, down and up on a scratch
  database; `expected_schema.sql` regenerated from it). The worker writes it when it starts and at the top of
  every batch, before the batch is claimed: that commit expires every loaded row, and writing it after the
  claim made each message in the batch reload itself - which the consent query-count test caught as 65
  selects for 50 recipients where there had been 15.
- **The reaper.** `reap_stuck_campaigns` now has a second half: a running campaign whose marker is older
  than `RUNNING_FLOOR` (two hours) is stopped, with the reason on the row and a log line carrying how long
  it had been silent. A row written before the column existed is judged on `queued_at`, which is when
  anything last certainly happened - reading it as "never moved" would stop live sends on the first sweep
  after the deploy.
- **The allowance.** Only what never left comes back. The messages already sent are sent, and returning
  their allowance would let the workspace spend the same day twice.
- **The tests.** Three, in `tests/integration/test_a_campaign_that_stopped_moving_is_stopped.py`, and the
  pair Main asked for is there: a row touched five minutes ago is left alone, a stale one is stopped and
  gives back exactly its three pending messages, and a markerless row is judged on when it was queued.
  Proved red in both directions - deleting the running half fails the two reap tests, and removing the floor
  (reaping every running row) fails the leave-alone test, which is the half that damages a customer. A fourth
  test runs a campaign to the end and asserts the marker was written; proved red by deleting both writes.

## Hosted CI has been red on every push - finding, 29 Dec

Main reported the repo's own CI failing on every push to main while the local gate is green, and the "run
failed" mail landing in Syed's inbox. Two jobs, two different causes, both found from the run logs of
`52381850277` (commit `7fd85c2`).

**Backend tests: one test, and it was reading the shape of the box's own DATABASE_URL.**
`test_the_ssl_setting_decides_the_connection.py` built its contradictory URL as `settings.DATABASE_URL +
"&sslmode=bogus-not-a-mode"`. That is only a query string when the URL already has one. The local gate's URL
is `postgresql://postgres@/crm_phone_1218?host=/tmp`, so the append landed in the query and the test passed
for months. CI's URL has no query at all, so the same append became part of the *database name*:
`database "crm_test_r3768_1798490751&sslmode=bogus-not-a-mode" does not exist`. Fixed by building the URL
with `urlsplit`/`urlunsplit` instead of string-concatenating, with the reason written next to it. Proved red
by running the file against a DATABASE_URL with no query string, which reproduced CI's exact error, and
green after, in both shapes.

**PDF in the deploy image: the workflow sets a flag the application refuses in production, and the
application is right.** The container step writes `FILE_STORAGE_ALLOW_UNMOUNTED=true` into its env file, and
`file_store.startup_problem` refuses exactly that combination when `ENVIRONMENT` is production - which is
what the image runs as. The guard exists because that flag says the files may be lost on restart, and a
deployment that silently drops a setting is the harder failure to find. So the workflow is what is wrong,
not the check: the smoke run should look like a deployment, with a real mounted directory, rather than
borrowing the development flag. Proposed change, not yet made: drop `FILE_STORAGE_ALLOW_UNMOUNTED` from
`/tmp/ci.env`, set `FILE_STORAGE_DIR=/data`, and run the container with `-v "$PWD/.ci-files:/data"` so the
startup check passes for the reason it exists.

## Hosted CI is green on main again - run `52412764787`

Every push to main had been failing the CI workflow while the local gate was green. Three separate causes,
none of them the product, all found from the run logs:

1. **A test read the shape of one box's DATABASE_URL** (`afa732a`). `test_the_ssl_setting_decides_the_connection`
   built its contradictory URL by appending `&sslmode=...`, which is a query string only when the URL already
   has one. The local gate's URL carries `?host=/tmp`; GitHub's has no query, so the append became part of the
   database name. Proved red by running the file against a URL with no query string, and confirmed in
   GitHub's environment on run `52399338384` (Backend tests -> success, Run pytest -> success).
2. **The workflow turned off a guard to make a production image start** (`76a95ec`). The container step set
   `FILE_STORAGE_ALLOW_UNMOUNTED=true`, which `file_store.startup_problem` refuses on a production
   deployment on purpose. The step now gives the container a real mounted `/data`.
3. **The container had to start as root** (`3177864`). The mount arrives owned by root and the entrypoint
   chowns it then drops to appuser, which it can only do when the process starts as root. `--user 0` on the
   `docker run` is the thing that does it. `RAILWAY_RUN_UID=0` was tried first and does nothing: the
   entrypoint never reads it, it only checks the uid it actually has.

Evidence: CI run **`52412764787`** on `3177864` completed **success** - Frontend build, Backend tests and PDF
in the deploy image all green - with the PDF job's `Start the container and serve one request`,
`Refuse to start on a role that can bypass row level security` and `Report what it cost` steps each
conclusion `success`. Those last three had not executed in weeks, so the security check among them was
silently not running; it runs again and it passes.

Nothing was muted or deleted to make the emails stop.

## The stacked deal row's controls, pressed - MERGED as `0882206`

The deals driver opened the close dialog and nothing else. The stacked rows below md carry notes, tasks and
delete, and none of them had been pressed by anything but a person. The driver now opens each with a real
click, checks the dialog's own words (the notes dialog names the deal and its value, delete asks "Delete this
deal?"), and dismisses each rather than confirming - the delete would remove a deal every later run needs.

Two failed attempts before it worked, both my driver rather than the page: the delete control's aria-label is
"Delete deal 3" and I matched it against a pattern built from "Delete for deal". The lesson is the same one
this file keeps recording - a check that reports a missing control has to be sure it looked for the right
name first.

## A deal knows its own currency - MERGED as `5bb84b7`

**The finding.** A quote has carried its own currency since it was built; a deal never did. A deal's amount was
printed, summed and forecast in whatever the workspace's currency happened to be that day, and the rule for
"what currency is this document in" was spelled four times in four services with two different fallbacks
(one hard-coded `USD`, one `INR`). So changing the workspace's currency silently restated every historical
deal, and two deals written months apart could be added together under a code neither was priced in.

**The fix.** One resolver - `app/services/money.py:new_document_currency` - and a column. `deals.currency`
is `NOT NULL DEFAULT 'INR'`, backfilled from `tenants.currency` in `0096_a_deal_knows_its_currency` so an old
deal keeps the code it was written in. `DealOut` returns it, and the four old spellings in
`finance_service`, `quote_service`, `ai_tools` and `lead_service` now call the resolver instead of repeating it.

**On screen.** `DealsTable` prints each row in that row's own code; `DealsKPI` adds the rows up only when they
agree on one code and says "Mixed currencies" when they do not, because a sum of rupees and dollars is a
number with no unit.

**The tests.** `tests/integration/test_a_deal_knows_its_currency.py` (4) - a deal is written in the
workspace's currency, a later change to the workspace does not relabel it, a converted lead hands its deal the
currency, and the resolver falls back rather than guessing. `crm_frontend/src/deal-currency.test.tsx` (3) - the
table prints two codes on one page, the cards refuse to add them, and still add them when they agree.

**Proved red before trusted green.** Writing a deal with no currency of its own failed two of the four backend
tests; printing one code for every row and summing anyway failed two of the three frontend tests. Restored,
both green.

## A credit note takes money off an invoice - IN PROGRESS

**The finding.** There was no credit note anywhere in the product. The only ways to change what a customer
owes were to void the whole invoice, which erases the charge, or to record a payment, which reduces the
balance by saying money arrived. Neither can say "400 less, because the customer returned one of them". The
test file for invoice reconciliation says so in its own words ("the nearest thing to a credit note is a
cancelled invoice"). And the rule for what is still owed - total minus payments - was written out five times:
the response model, the payment check, the receivables board, the dunning sweep, the follow-up queue, the
assistant's unpaid total and the sales summary. A credit note had nowhere to land in any of them.

**The fix.** `credit_notes` is a table (migration `0097`), a row per document: number, amount, the invoice's
currency, a reason, who wrote it, and a forced row-level-security policy like every other tenant table. The
invoice keeps its total - it is a document the customer holds - and `CreditNote` only changes what is owed.
`invoice_outstanding()` in `app/services/money.py` is now the one answer to that question, and every reader
above calls it or its SQL twin (`credits_by_invoice`, `credited_expression`) instead of doing its own
arithmetic.

**What it refuses, and why each refusal is the honest one.** A draft, because a draft is edited rather than
credited and there is no charge to take anything off. A voided invoice, because voiding already took the whole
charge off. An amount above what is left, because a credit larger than the debt is a refund and refunds are
not in this build. The ledger gets the mirror of what issuing wrote: credit receivable, debit revenue and
tax payable in the proportions the invoice was priced in, so the tax summary does not go on saying the
workspace collected tax it has since given back.

**On screen.** A "Credit note" item on the invoice row opens a dialog that says what is still owed and asks
for an amount and a reason. The dialog does not decide whether an amount is too large; the server does, and the
dialog shows the sentence it wrote. A credited invoice shows its balance with "400.00 credited" beside it, so
the number is explained rather than just smaller.

**The tests.** `tests/integration/test_a_credit_note_takes_money_off.py` (6) - the credit takes exactly its
amount off, every reader counts it (board and sales summary, not only the invoice), an amount above what is
left is refused and exactly what is left is allowed, a payment cannot exceed what the credit left, the note is
in the invoice's currency after the workspace's changes, and a draft or a voided invoice cannot be credited.
`crm_frontend/src/credit-note.test.tsx` (3).

**Proved red.** Forgetting the credit in the balance failed 3 of the 6 backend tests; forgetting it in the
receivables board failed the reader test on its own; making the dialog submit an empty ask and drop the
sentence about the total staying failed 2 of the 3 frontend tests. Restored, green.

**Two guards caught real things again.** The RLS schema test refused a new tenant table with no forced
policy, and the tenant sweep refused the new route until it was given a body it could send - without that it
answered 422 before it ever asked whose invoice this was, which would have hidden a cross-workspace read.

## Sales targets against actuals - IN PROGRESS

**The finding, and it is two findings.** The queue has said for weeks that "the weighted forecast exists; a
target to compare it to does not". Reading the code for it turned up the reason a target could not have been
honest even if the table had existed: **a deal recorded that it was won but not when.** `Deal` had
`created_at`, `expected_close_date` and a stage, and nothing else; the only record of the moment a deal closed
was an `audit_logs` row with `action = 'close'`. So "what did we sell in Q3" had no column to ask.

**The fix.** Two parts, because the second is worthless without the first.

1. `deals.closed_at` (migration `0098`), set when a deal closes won or lost, cleared when it is reopened, and
   backfilled from the audit trail where the trail has a close row. A deal that closed and was reopened and
   closed again gets the latest close. A deal with no close row keeps NULL rather than being guessed into a
   period.
2. `sales_targets`: a period, an amount in cents, a currency, and optionally one person. Setting the same
   period twice replaces the target, because two targets for one period is a question with two answers.

The comparison is `GET /v1/api/sales/targets/progress`: what was won inside the period, per currency, with the
percentage and the gap computed on the server so a screen and a report cannot disagree. A won deal counts in
the period it CLOSED in, not the one it was created in and not the one it was expected to close in. And a won
deal with no closing date counts in no period - it is reported as `won_deals_without_a_date` rather than hidden
or filed somewhere convenient, because "we hit the number" is a different sentence when rows are missing.

**On screen.** A sales-target card at the top of the deals screen: the target, what has been won, the percent,
the gap, and the sentence about undated won deals when there are any. It does not compute the percentage and it
does not decide whether an amount is valid; the server answers both.

**The tests.** `tests/integration/test_a_target_is_measured_against_what_closed.py` (6) and
`crm_frontend/src/sales-target.test.tsx` (3). Proved red: removing the closing moment from the close path (and
the clear from the reopen path) failed 3 of the 6 backend tests; hiding the undated count failed the one that
names it.

**A guard caught the new routes again.** The tenant sweep refused `DELETE /sales/targets/{target_id}` until the
fixture had a target of the owner's to refuse, which is exactly the silent narrowing it exists to prevent.

## The customer's own page - IN PROGRESS

**The finding.** The queue has carried this since the first sweep: "a pay link exists; the customer's history and
documents do not". A customer could open one invoice and pay it, and could see nothing else - not what else they
had been billed, not what they had already paid, not what a credit note had taken off. Every one of those
answers existed in the workspace and none of them existed for the person they were about.

**The fix, and what protects it.** A portal link is a signed token naming a workspace, a customer and a version,
with its own key derived separately from the pay-link key and the unsubscribe key, so no one of those tokens can
be used as another. Nothing is stored but the version: cancelling a link increments it, and every link already
in somebody's inbox then names an old version and is refused with 410 - "the business cancelled this link",
which is a different sentence from "this link is broken" and points at a different next step.

The page itself is served by the API as HTML, like the pay page, because the person opening it is the customer
and has no session. What it shows is decided by their invoices, not by the token: number, status, total, and
what is still owed - from the one resolver, so a credit note shows up as a smaller balance without the portal
knowing what a credit note is. What it does NOT show is anything about the person reading it: no email, no
phone, no address. A portal link travels through mailboxes and forwarding, so a page that printed them would
leak them the first time somebody forwarded it.

**Reachable from a screen.** A "Copy portal link" and a "Cancel old link" button on the contact drawer, which
ask the API for the link and put it on the clipboard, and show it on the page when the browser refuses the
clipboard. A link nobody can find is a feature that only exists in the API.

**The tests.** `tests/integration/test_the_customer_portal.py` (5) - the page shows what is owed after a payment
and a credit, another workspace's page shows nothing, a cancelled link is 410 and the new one works, a token not
signed here is refused and a pay-link token is not accepted as a portal token, and a member's login is not what
opens a customer's page. `crm_frontend/src/portal-link.test.tsx` (3).

**Proved red.** Printing the customer's email and phone on the page failed the page test; accepting a cancelled
version failed the revocation test; making the cancel button ask for the link instead of revoking failed the
frontend test. Restored, all green.

## Email sequences - IN PROGRESS

**The finding.** The queue's line was exact: "automations can send; there is no drip with stops and exits".
The engine that exists (`app/models/automation.py`, `app/services/automations.py`) is one step - a trigger, a
wait, one action - and its trigger vocabulary is two events. Nothing cancels a pending run, so "follow up three
times unless they answer" could not be written down anywhere in the product. A customer who replied on Monday
got the Thursday follow-up anyway, and nothing on the row said why.

**The fix.** Three tables (migration `0100`): the sequence, its ordered steps (position, wait, action, channel,
template), and one run per subject per step, unique on all four so a trigger firing twice cannot send the same
message twice. Steps are replaced wholesale rather than edited one at a time, because a sequence's meaning is
its order.

**The exits are the point.** Before every step the run asks whether the customer has replied on their number
since the run began, whether they have paid an invoice, and whether the sequence is still switched on. A run
that stops gets the state "stopped" and the reason in words - "The customer replied, so the sequence stopped."
Consent is asked at send time, every time, exactly as the automations do, because a customer can withdraw
between step one and step two. Nothing sends until somebody switches the sequence on.

**On screen.** A sequences card beside the automations in Settings: the steps in order with their waits, a
switch to turn it on, an editor that adds steps (a task or a template send, with the channel and template
picked), and a runs list that prints the reason each row ended - which is where "it kept sending after they
answered" would show up if it ever did.

**The tests.** `tests/integration/test_a_sequence_has_steps_and_exits.py` (5) - both steps send with the wait
between them, a reply stops step two with the reason on the row, a payment stops it, a sequence that is off
sends nothing, and one with no steps cannot be switched on. `crm_frontend/src/sequences-card.test.tsx` (3).

**Proved red.** Removing the exits failed the reply and payment tests; never queueing the next step failed the
two-step test; dropping the reason from the run list failed the frontend test.

**Guards that caught real things.** The tenant sweep refused the new routes until the fixture had a sequence of
the owner's to refuse and a body for each write; the schema guard caught two id indexes the migration made and
the models did not declare; the docstring guard caught three public methods that arrived bare; and the sweep
also caught the routes answering 400 instead of 404 for another workspace's sequence, which is now its own
error type.

## The report builder - IN PROGRESS

**The finding.** The queue's line: "the KPI and sales-summary routes are fixed reports" (line 502), and "a
query surface over every model; the fixed reports answer the common questions; the odd one has no answer"
(line 630). Reading the code confirms it: five hand-written answers - `/analytics/dashboard/kpis`, `/analytics/kpis`,
`/analytics/sales-summary`, `/finance/gst/summary`, `/finance/receivables` - each written for one question. A
workspace that wants "deals won by seller by month" or "overdue invoices by state" has no way to ask.

**The design, and why it is bounded.** A report is a SAVED DEFINITION over a closed registry, never a query
surface over every model. A builder that lets a caller name any table or column is an injection surface and a
cross-tenant leak waiting to happen, so `app/reports/datasets.py` declares the six datasets (deals, invoices,
payments, contacts, leads, credit notes), the columns each one offers, and the filter operations each column
allows. A report can only name what is in that registry; anything else is refused BY NAME, which is the
difference between "fix this column" and "something about your report is wrong". The plumbing - id, tenant_id -
is not in the registry at all.

**What it does.** `reports` (migration `0101`) stores the dataset, the columns, the filters and the grouping, with
a forced RLS policy like every other tenant table. `ReportService` validates the definition every time it runs,
not once when it was saved, so a report saved before a column was removed is refused with that column's name
rather than failing halfway through a query. It always adds the tenant filter itself, never trusting the caller
to. Grouped reports sum the number and currency columns and add a count. A run answers at most 1000 rows and
says when there were more; the export is the same answer as CSV.

**On screen.** A report builder on the Reports page: pick a dataset, tick columns, group, save, run, and the rows
render in a table. The choices come from the registry through `GET /reports/datasets`, so the screen and the
builder cannot drift apart.

**The tests.** `tests/integration/test_a_report_is_a_saved_definition.py` (8) - the registry is what a screen
builds from and the plumbing is not in it, a report with no filters answers only this workspace's rows, a
grouped report sums the money column, an unknown column is refused by name (including a real column from another
dataset), a filter operation a column does not offer is refused, a saved report is re-validated when it runs,
another workspace gets 404 and cannot delete it, and the export is a CSV with the same header.
`crm_frontend/src/report-builder.test.tsx` (3).

**Proved red.** Dropping the tenant filter from the query failed the workspace test; accepting unknown columns
failed two tests; offering a column the registry does not declare failed two frontend tests.

**Guards that caught real things.** The tenant sweep wanted a report fixture and caught the run and export
routes answering 400 instead of 404 for another workspace's report (now their own error type); the
response-model guard wanted the CSV export and the 204 delete declared; the docstring guard caught one bare
method; and the schema guard caught a JSON server default Postgres cannot compare, which is now no default at
all since the service always writes the lists.

## A lead with nobody behind it

**The finding.** The rotation was written for the path it was designed on. `lead_service.create_lead` asked
`round_robin.next_owner` and `lead_capture.submit` did not: it built its `Lead(...)` by hand with no owner, so
every enquiry from the public form arrived unowned while the workspace's own setting said leads were being
spread. Bulk import had the same shape from the other side - it put every row on the person importing, so a
list of 200 names went to one desk and the rotation never saw them. Read path by path: a lead could also end up
with no owner when auto-assign was off, which was correct but invisible, because the leads list had no way to
ask for "nobody owns this".

**The funnel.** `app/services/lead_ownership.owner_for_new_lead(db, tenant_id, creator_id)` is now the only
answer to "who owns a new lead": the rotation when the workspace has it on, the creator when a person typed the
lead themselves, and nothing when neither applies. `create_lead`, `bulk_create_leads` (per row, not per import)
and `lead_capture.submit` all call it, so a creation path added later cannot miss the rule by not knowing about
it - it has to go out of its way not to call this.

**Unowned is a state.** `GET /v1/api/leads/?unowned=true` filters to leads with no owner, and the leads screen
has an Owner filter with "Nobody yet" plus an "unowned" marker on each such row. A form submission with the
rotation off lands there on purpose, and now somebody can find it.

**Another gap in the same rotation, found while wiring it.** `round_robin.next_owner` dealt to the next person
by id with no role filter, so a viewer - who can read a lead and change nothing - could be handed one.
`assignment.assignable_members` already knew the rule (admins and members, never a viewer), so the rotation now
reads that same list rather than its own query.

**The tests.** `tests/integration/test_a_lead_nobody_owns.py` (11) - a form lead is rotated when auto-assign is
on and left unowned when it is off, an import rotates row by row and leaves rows unowned when off, a lead a
person types stays theirs, `?unowned=true` lists only the unowned ones while the normal list still returns both,
the rotation never deals to a viewer (the viewer is created first by id, so a filter-less rotation picks them and
the test fails), and it skips a viewer.

**What the gate caught, and what it changed.** Three faults, all real: the assignment route depended on bare
authentication rather than a role (now `require_member()`, since a viewer cannot be set Available anyway); the
action-inventory report was stale; and two existing capture tests asserted the exact list of notes on a lead, which
now carries the assignment line too. Those two were adjusted to ask for the enquiry notes rather than for the only
note, which is the recorded, deliberate adjustment rather than a test invented to satisfy a counter - the assertion
still names the exact sentence the person wrote.

**Proved red.** Removing the role filter from `next_owner` failed the viewer test; dropping the owner from the
capture form failed the form test; restoring `owner_id` in bulk import failed the per-row test; dropping
`Lead.owner_id.is_(None)` from `lead_repo.list_all` failed the filter test. The first attempt at the viewer test
passed under the mutation - the viewer happened to be second by id - so it was rewritten to create the viewer
first, and it then failed as it should.

**The shape, settled against what established products do.** Syed is right that a lone per-person boolean is not
the feature: Dynamics 365 has assignment rules with modes, and HubSpot has ownership rules with availability and
capacity. The shape being built is the smallest honest slice of that, in the order the product names it:

1. "Round robin" is the name; the workspace switch reads "Assign new leads round robin" (the column is
   `tenants.round_robin_leads`, unchanged).
2. The pool is who the rule covers: every active member by default, with a checkbox to leave somebody out
   (`users.in_lead_pool`, migration `0108`).
3. Available and Away per person (`users.assignment_status`), the person's own temporary state that an admin can
   also set. Round robin skips anyone Away. Pool membership and Away are two different questions and stay two
   columns.
4. One fallback owner (`tenants.lead_assignment_fallback_user_id`), defaulted to the workspace owner. If they are
   Away too the lead is left unassigned and the unassigned count is visible, rather than parked on somebody who
   cannot act on it.
5. Creation only: never on edit, and never a lead that already has an owner.
6. One activity line per assignment naming who and when.

**Deliberately out** until a customer asks: condition-based rules and priority lists, load balancing and capacity
caps, shift timing and online presence, weighted distribution, queues as a target, and expiry timers.

**Built so far.** The rotation itself honours the pool, Away and the fallback, with four tests for it
(`test_somebody_left_out_of_the_pool_is_not_dealt_leads`, `test_somebody_who_is_away_is_skipped`,
`test_the_fallback_owner_takes_it_when_nobody_is_available`,
`test_a_lead_is_left_unowned_when_the_fallback_is_away_too`), each proved red by removing the filter it covers.
The endpoints are in: `PATCH /v1/api/roles/users/{id}/assignment` (status is the person's own, pool membership is
an admin's, and a viewer cannot be set Available), and the workspace's fallback owner through the existing
`PATCH /v1/api/tenants/{id}` with the person required to be in this workspace and not a viewer. The product has no
owner column, so "defaulted to the workspace owner" is implemented as the workspace's first admin, chosen by id,
and named that way in the code. The assignment line is written too: one note on the lead naming the person and
saying it was the round robin, so "why is this mine" has an answer on the record.

On screen: the capture card's switch is named "Assign new leads round robin", the Team tab names the fallback
owner, and each member row carries an Available/Away control they can set for themselves (an admin can set it for
anyone). The team list exposes both states so an admin can see who is away rather than guess.

The pool checkbox is on the member row too, for admins: "In rotation", which is the decision made once, next to the
Available/Away control that the person sets for themselves.

## A viewer sees the buttons

**The finding, measured.** Thirteen screens call a write mutation and carry no role guard at all: Campaigns,
Companies, CustomFields, Deals, Duplicates, InboxPage, Inventory, Mailboxes, PlatformConsole, PlatformSupport,
PriceBook, Tasks and Templates. Finance, Contacts and Settings do guard, and Leads does not. A viewer signing in
sees Convert, Create, Launch, Adjust stock and Delete, presses one, and gets a 403 from a server that was right.

**A second fault in the guard itself.** `RoleGuard` compared with `allowedRoles.includes(user.role_name)`, and
`knownRole` compared the same way. The API compares role names case-insensitively, so a name that arrived as
"Admin" hid the screen from the administrator it was meant for, and a role this build does not know was treated
as nobody rather than as the reader the API would accept.

**Fixed in this commit.** `knownRole` lowercases before comparing, `RoleGuard` goes through `roleAllows`, and
`src/hooks/useCanWrite.ts` is the one answer a screen can ask for "may this person write at all". Four tests in
`src/role-guard.test.tsx`, and the case-insensitive one failed before the fix.

**Done, batch one.** Tasks (mark done, reschedule, cancel), Inventory (New product, Adjust stock) and Companies
(New company, Remove a person) ask `useCanWrite()` before offering a control. Four tests in
`src/a-viewer-sees-no-write-control.test.tsx`, each rendering the screen twice - as a viewer and as a member - so a
guard that hid the control from everybody fails rather than passes. Removing the guard from Tasks fails the viewer
case, which is the red proof.

**Done, batch two.** Campaigns (New campaign, the empty state's own Build-your-first-campaign button, and Send
them again on a campaign that had messages held back), CustomFields (the add-a-field form and Remove) and Duplicates
(Keep this one, which is the merge). Where hiding the control would leave a sentence claiming the person can do it,
the sentence changes too: a viewer reads "An admin or member can send them again", "An admin or member can add one",
and "An admin or member picks the one to keep". Ten more tests in the same file, so it now renders seven screens and
one campaign detail twice each. Five mutations, one per control, and each one fails the viewer case: unguarding the
CustomFields Remove button, passing `canWrite={true}` to both Duplicates sides, unguarding the Campaigns header
trigger, unguarding the empty-state button, and unguarding Send them again. The fourth of those initially passed -
the mock returned one campaign, so the empty state never rendered - which is why the list is now switchable and a
test renders the screen with no campaigns at all.

**Done, batch three.** Deals and Mailboxes.

Deals was the biggest surface left and it needed more than a hidden button. A viewer gets no New deal, no Delete
(the table row and the stacked card), no Reopen (the board card, the table row, and the list row), and the stage is
a word rather than a dropdown whose every pick the server would refuse. The drag is off too: `isDragDisabled` on
every card, because a card a viewer can pick up and drop into Won is a gesture that ends in a 403.

Mailboxes: Connect Outlook, Sync now and Disconnect, with the empty state saying "An admin or member can connect
one" instead of telling a viewer to connect one.

**A finding this batch did not fix, and will not hide.** Deals opens two dialogs that write through shared
components: `DealNotesAndFiles` (a note, a file), `RecordTasks` (a task) and `RecordTags` (a tag). Those components
are used from contacts and leads too, and none of them knows about roles. Hiding the Deals entry points would take
away read access a viewer is allowed, so the entry points stay and the guard belongs inside the shared component,
once, for every screen that uses it. That is the next slice: `RecordTasks`, `DealNotesAndFiles`, `RecordTags`,
`RecordNotes` and anything else under `src/components/` that posts. Recorded here rather than half-fixed in one
caller.

**Eight mutations, one per control, each failing the viewer case:** drag enabled for everyone, New deal unguarded,
the stage dropdown shown to everyone, the table Delete unguarded, the table Reopen unguarded, the card Reopen
unguarded, Connect Outlook unguarded, and the mailbox row's Sync/Disconnect unguarded. Two of them passed on the
first attempt and were not called covered: the stage dropdown passed because the word and the dropdown both render
the stage name as text (so the test now asserts on the combobox role), and the table Reopen passed because the test
only looked at the board (so it now switches to the list and checks there too).

**Done, batch four: InboxPage**, which is a batch on its own because it carries the most controls of any screen.
A viewer gets no Send message, no Send a template, no Suggest replies, no Summarise, no Detect mood on a message, no
Dismiss on a follow-up row, no Send-an-invoice select, no Save as reply, and the Owner select is disabled. The reply
box itself stays, disabled, reading "An admin or member can reply in this thread", because a thread a viewer can
read with no explanation of why it cannot be answered is the same lie in a quieter form.

Two of those are paid calls rather than writes - Suggest replies and Summarise spend on the AI service - and that is
the reason they are behind the guard too, not just the 403.

**Six mutations, each failing the viewer case:** send unguarded, template unguarded, suggest unguarded, summarise
unguarded, the Owner select ungated, and the composer's placeholder reverted. The dismiss, invoice-select,
detect-mood and save-as-reply guards are written and reviewed but have no test yet: each needs a fixture this screen
does not otherwise use (a follow-up row, a sendable invoice, a message with no sentiment, typed text in the box).
Recorded here rather than counted as covered.

**Still to do, in batches of three or four, each with the same two-way test:** PlatformConsole, PlatformSupport,
PriceBook, Templates, Leads, the shared components above, and the four untested InboxPage controls.
