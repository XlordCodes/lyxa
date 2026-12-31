# Launch config

Every setting this product reads is in `crm_backend/.env.example`, with its
default and one line on what goes wrong when it is unset. This page is the short
version: what to set before the doors open, what fails loudly, what fails
quietly, and what waits for launch.

Read it against `crm_backend/app/core/config.py`, which is the list itself.

## Set these before the doors open

These six are the ones that let the app start, serve and do the wrong thing.
Each has a default that is right for a development machine and wrong for a
deployment.

| Setting | Default if unset | What quietly goes wrong |
| --- | --- | --- |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | Every link that leaves the product points at localhost: email verification, password reset, unsubscribe, the customer portal, the pay page. Mail still sends. |
| `RESEND_API_KEY` | none | Every email is suppressed with a logged warning. Verification, invitations and resets never arrive. |
| `DEFAULT_SENDER_EMAIL` | `onboarding@resend.dev` | The verification mail sends from Resend's shared test sender, which delivers only to the account owner. Everybody else never gets it. |
| `AI_PRICE_PAISE_PER_1K_INPUT`, `AI_PRICE_PAISE_PER_1K_OUTPUT`, `AI_MONTHLY_BUDGET_PAISE` | `0` | Every AI call is recorded at cost 0 and no workspace has a ceiling. Real spend, an allowance screen showing nothing, no cap. |
| `INGEST_EMAIL_DOMAIN` | `inbound.example.com` | Every workspace's ingest key is an address on a domain nobody routes. Forwarded mail never arrives, and nothing errors. |
| `PLATFORM_SENDING_DOMAIN`, `PLATFORM_SENDING_DOMAIN_VERIFIED` | `send.lyxa.app`, `false` | Platform-key email refuses to send until the domain is real and confirmed. Loud at the first send, quiet until then. |

Then the required set, which stops the process if it is missing:
`DATABASE_URL`, `APP_DB_USER` and `APP_DB_PASSWORD` (the API must not connect as
the table owner, or row level security is bypassed), `ENCRYPTION_KEY`,
`JWT_SECRET_KEY`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`.

And these are deployment decisions with a safe default, but a deployment should
make them on purpose: `FILE_STORAGE_DIR` (a mounted volume, or every uploaded
invoice dies with the container), `BACKEND_CORS_ORIGINS` (empty refuses every
cross-origin request), `REDIS_PASSWORD` and `REDIS_SSL`, `DATABASE_SSLMODE`
(`verify-full` plus `DATABASE_SSLROOTCERT` when the database is off the machine),
`OPS_METRICS_TOKEN`, `SENTRY_DSN`, and `LEGAL_TERMS_VERSION` and
`LEGAL_PRIVACY_VERSION`, which every signup records.

## Loud versus quiet

**Fails loudly**, so an unset value is found in minutes:

- A missing required setting: the process refuses to start.
- `FILE_STORAGE_DIR` that is not a mount: startup refuses, unless
  `FILE_STORAGE_ALLOW_UNMOUNTED` is set for a development machine or a test.
- `PLATFORM_SENDING_DOMAIN` that is an apex, has a scheme, a port or whitespace:
  startup refuses.
- A database role that can bypass row level security: startup refuses, unless
  `ENFORCE_DB_ROLE_SAFETY` is turned off.
- A workspace with no Resend key, or a platform send while the domain is
  unverified: the send refuses with a sentence rather than pretending.
- A mailbox sign-in with no Microsoft registration: Microsoft refuses, and the
  screen says the connection failed.
- A pool and worker count that cannot fit `DB_MAX_CONNECTIONS`:
  `tests/integration/test_connection_budget.py` fails before a deploy does.

**Fails quietly**, which is why the list above exists: the six in the table, plus
`OPS_METRICS_TOKEN` (dashboards go empty), `SENTRY_DSN` (no errors reported
anywhere), `REDIS_PASSWORD` and `REDIS_SSL` (a reachable Redis without either is
a way around the API), `DATABASE_SSLMODE` (encrypted if offered, never verified),
and the legal versions (every signup records `unpublished`).

## Deferred to launch

Not configuration: work that waits on somebody outside this repository.

- **A verified sending domain.** `PLATFORM_SENDING_DOMAIN` has to be registered
  and verified in the platform Resend account, with its own SPF and DKIM. Until
  then, workspaces with their own Resend key send as themselves and everybody
  else is refused.
- **Calendar connect.** Waits on Google's OAuth verification for the app.
- **E-invoicing.** Waits on an IRN provider's signup and KYC, which happens
  before launch.
- **A Microsoft app registration.** The `MS_GRAPH_*` settings are read and the
  connection path is built, but a mailbox sign-in needs a registration in Entra
  with the redirect URI set here.
