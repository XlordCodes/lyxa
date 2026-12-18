# The harness

`crm_backend/ops/harness/run_harness.sh` is a required check beside pytest. A
pull request does not merge unless both are green.

It exists because the pytest suite stayed green through bugs a person meets on
their first minute in the product. Every pytest route test runs on the owner
connection, where row-level security is bypassed, and the fixtures are written by
hand. So the suite could not see:

- two public auth routes that returned zero rows under the app role, because a
  signed-out request has no tenant and the policy hid the user;
- a report whose money-owed query filtered on statuses the product never writes;
- a report that counted drafts as invoiced money, because the fixtures used a
  status the product never writes;
- any screen at all.

## What it runs

1. **sweep** - every GET route in the served OpenAPI document, called once with a
   real token as the `crm_app` role on a database built by `alembic upgrade
   head`. Any 5xx fails.
2. **flows** - the routes a signed-out person uses: sessions create and revoke,
   MFA enrol, confirm with a real TOTP code, sign in with a code and with one
   recovery code (and the same recovery code refused the second time), email
   verification with a token minted by the application's own code, and contact
   import preview plus commit.
3. **screens** - every main screen in a browser against the built frontend,
   failing on a console error, an unhandled rejection, a 5xx, the shell's load
   failure copy, or a screen whose own content never rendered.

## Running it

```
bash crm_backend/ops/harness/run_harness.sh
```

It creates its own database, applies the migrations, creates the app role, seeds
a workspace, starts the API as the app role and the built frontend on their own
ports, runs the three checks, and drops the database. Logs land in `/tmp/harness`
(or `$LOG_DIR`). Nothing it does touches a development database.

## Reading a failure

Every line names the route or the screen:

```
FAIL Finance: 500 http://127.0.0.1:8100/v1/api/finance/receivables/aging
- Contacts: the screen is showing a load failure
- 500 /v1/api/auth/users/me
```

## Proving a check can fail

A check that has never gone red is a comment with a passing test around it. Two
rules, learned the hard way in one night:

1. **Mutate the thing the check reads, then confirm the mutation landed.** Twice
   a mutation was pointed at a value nothing read - the driver's own default for
   a base URL the harness overrides, and a fallback branch that re-measured with
   the original value - and both times the check "passed" the mutation. Before
   believing a mutation, print the value from inside the code path that uses it
   (`console.log` next to the fetch, not the config file you edited), and look at
   that line in the run's own log.
2. **Read the log the run wrote, not the one you remember.** Logs are overwritten
   by the next phase; if the evidence and the file disagree, the run you are
   reading is not the run you changed.

## Known limits

- The seed is one admin and one workspace. A screen that needs a deal or an
  invoice to render its real content is checked for its empty state, not its
  populated one.
- The browser step runs against the built bundle, so a dev-only regression in
  Vite's dev server would not show up.
- The API runs on one worker, so nothing here covers a multi-process race.
- The build stamp catches staleness and careless reuse, not someone with write
  access to `dist` who also edits the stamp. The manifest in
  `dist/build-stamp.json` proves the bundle is the one this source built; it is
  not signed, so it cannot prove the bundle is the one this source built *and
  nobody edited both*. The answer to that person is code review, not a hash.
