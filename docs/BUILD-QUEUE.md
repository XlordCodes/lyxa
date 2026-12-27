# Build queue

The state of the build, kept here so it does not depend on any one stretch remembering it.

Three rules. This file is updated in the same commit as the work it describes, never in a follow-up,
so the file and the code cannot disagree. An item leaves only when it is fixed and verified, or when
it is dropped with the reason written down - nothing leaves for being old. A stretch that lands
nothing still gets a line saying what it attempted and why it did not land.

Newest first. "Verified" means the test that was red before the fix, or the command and the number it
printed.

## Open

| Item | State | Why, or what is next |
| --- | --- | --- |
| A test's committed rows outlive the test | Fixed and verified, `24d9054` | The gate gives each slice its own database (conftest provisions `<base>_r<pid>_<ts>` per pytest process, and the gate runs one pytest per slice), so the hole is inside a slice: `committing_client` commits for real, and its rows stayed behind for the rest of the run. A test that reads across tenants then passes alone and fails in the gate, which is what happened to the gst test. Two fixtures committed for real - `committing_client` and `app_role_client`'s owner session - and neither cleaned up. Both now delete the rows of every workspace created above a high-water mark. The experiment passed: the gst test reads unscoped and the gate is green on 2282 tests, so the database really does hold nothing another test committed. The cleanup also exposed a hidden dependency: the invite tests named `role_id=1`, which existed only because an earlier test left it behind. Known limit, tolerable for now: a committing test that writes into a workspace that already existed is not cleaned up, and no test does that today; it would show up as a leftover row in a slice, which is exactly what the gst test is watching for |
| The per-process test databases are never dropped | Fixed in this commit | Same class as the orphaned gate databases, and a faster leak: one full migrated schema per pytest process, `<base>_r<pid>_<unix-ts>`. The same sweep now covers them with the same rule and the same floor - no state directory, so age is the only question, and the age is in the name. Six on this box were already past the floor when it was written |
| The frontend/backend contract seam: nothing compares what the frontend sends with what the backend accepts | Fixed in this commit, with a known limit | Routes are covered by the inventory script and field names only against mocks on both sides, so a rename keeps both suites green and 422s in production. Preferred shape is request and response types generated from the backend's own OpenAPI schema and used by the frontend client, so a rename is a build failure. Interim shape if that is too large: take the literal payloads the frontend builds and validate each against the backend's schema for that route. Built as the interim shape, and it holds up better than expected: `crm_frontend/scripts/api-payloads.mjs` reads every `api.<verb>()` call out of the frontend's own source with the TypeScript parser and writes the method, path and object-literal keys to `docs/api-payloads.json`; a pytest validates every one of them against `app.openapi()`. 201 calls, 84 with a body: **46 literal, 4 with a spread, 34 not literal**. So 50 of 84 bodies are checked against the schema today. Proof: renaming `purpose` in the backend's `WhatsAppTemplateSendIn` turned the frontend's SendTemplateDialog payload red, naming the file and the line. The limit is the 34: a body built from a variable or from component state has no keys to compare, and those are exactly what generated types would cover - that is the case for codegen, and it is a separate decision |
| A campaign stuck in `running` | Waiting on a progress marker | `running` means a worker has it, and nothing records when it last made progress, so a dead worker leaves it looking live for ever. Needs a last-progress column written as messages go out, then the same reaper shape: stop it only when nothing has moved for a floor well past the longest real send, and leave a live one alone |
| A held campaign row cannot be re-sent by hand | Waiting, not started | From the per-contact throttle fix: a held row keeps its reason until the campaign is rebuilt. Needs a button and a route |
| The calendar-feed guard still lets the request reach an internal address | Open, named limitation | The peer address is checked before anything is read, so nothing internal is used - but a rebinding host can still cause a GET to an internal service. The URL allowlist stays the first line |
| The billing screen still offers a plan change it cannot make | Follow-up owed | The route answers 402 and says a payment is needed; the screen should say why before it is pressed |
| `frontend/narrow-layout.test.tsx:43` fires Escape and asserts `onClose` was called | Waiting, small | Nothing checks the drawer left the document. Assert it is gone |
| The saved-views hook has no test | Waiting, small | The component test mocks it entirely, so the fetching, the optimistic update and the error path are unproven |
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
