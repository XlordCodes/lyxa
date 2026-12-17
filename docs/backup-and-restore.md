# Backup and restore

Read from Railway's own documentation on 14 Dec 2026:
<https://docs.railway.com/volumes/backups>,
<https://railway.com/guides/postgres-backups-restores.md>,
<https://docs.railway.com/cli/postgres>. If any of this matters on the day, re-read
those pages first: the platform moves.

## What Railway provides

**Volume backups.** Every Railway database on a volume, and every other service with
a volume, can take scheduled or manual snapshots of that volume. Schedules and
retention:

| Schedule | Frequency | Kept for |
| --- | --- | --- |
| Daily | every 24 hours | 6 days |
| Weekly | every 7 days | 27 days |
| Monthly | every 30 days | 89 days |

- A Postgres service deployed from Railway's template **on the Pro or Enterprise
  plan** starts with daily, weekly and monthly turned on.
- **Everything else starts with no schedule at all**: databases on other plans,
  databases created before that default existed, and any other service with a
  volume. That includes the documents volume this product mounts. Turning a
  schedule on is a click in the service's Backups tab, and it is the difference
  between having a backup and believing you have one.
- Backups are incremental and copy-on-write, billed at the volume rate for the
  data unique to each snapshot.
- Manual backups are limited to 50% of the volume's total size.
- **Wiping a volume deletes all of its backups.** Backups protect against data
  mistakes, not against deleting the volume or the project.
- Restores go through the dashboard: a backup is restored into a new volume
  mounted at the same path, staged for review, then applied with Deploy. Restores
  only work into the same project and environment, and restoring removes backups
  newer than the one restored.

**Point-in-time recovery.** With PITR enabled, the Postgres image archives WAL
segments to a private bucket with pgBackRest and takes rolling base backups
(weekly full, daily incremental). The last 4 full backups are kept, which is a
restore window of roughly four weeks. Restoring creates a **new sibling Postgres
service** at the chosen timestamp; the original keeps serving. PITR requires the
official image (`ghcr.io/railwayapp-templates/postgres-ssl`, a major-version tag
such as `:16`), has no separate fee beyond bucket storage and egress, and only
covers time from the first base backup after it was enabled.

**Logical dumps.** `pg_dump` is the layer we control and the only one that
survives deleting the project. Railway's own guide recommends exactly the drill
this repository automates.

## What is not covered

- **Nothing is off-platform by default.** Volume backups and PITR both live inside
  the project. Deleting the project deletes all of it. A periodic logical dump
  taken somewhere else is the only answer to that.
- **No backup exists until a schedule is turned on.** The documents volume is in
  that category today.
- **The database and the documents volume are two separate things.** Restoring the
  database does not restore a single uploaded file, and a restored database that
  points at files which are not there looks fine until a customer opens one.

## What this repository does

`scripts/restore_drill.py` proves a restore, and `tests/integration/test_restore_drill.py`
runs it in CI on every push:

1. Take a custom-format `pg_dump` of the database.
2. Restore it into a clean scratch database.
3. Compare row counts, table by table.
4. Check that every table with a `tenant_id` is `ENABLE` + `FORCE` row level
   security with its `tenant_isolation` policy, read from the catalogs, so a
   restore that lost a policy is caught even when no row is read.
5. Re-run `ops/init-app-role.sh` against the restored database, then connect **as
   the application role** and require that it cannot read another tenant's rows.
   A restore that forgets this is the failure that only shows up in production.

One thing the drill tolerates on purpose: a `pg_dump` newer than the server
writes `SET` lines for settings the server has never had (`pg_dump` 17 writes
`SET transaction_timeout`, which a 16 server rejects). The drill restores
through `pg_restore`'s SQL stream, drops only the `SET` lines for settings the
target server does not list in `pg_settings`, says so on stderr, and runs
everything else with `ON_ERROR_STOP=1`. Without that, a restore on a mismatched
client fails on a line that has nothing to do with the data; with it, nothing
else is excused.

`scripts/verify_documents.py` checks that every `stored_files` row has its bytes
on disk at the recorded size, and fails loudly listing what is missing.

Both are meant to run after a restore and on a schedule:

```bash
# rehearsal, against a copy of production
DATABASE_URL=postgresql://... APP_DB_URL=postgresql://crm_app:...@host/db \
  python crm_backend/scripts/restore_drill.py

DATABASE_URL=postgresql://... FILE_STORAGE_DIR=/data \
  python crm_backend/scripts/verify_documents.py
```

## When a workspace has no admin

A workspace with no admin cannot be repaired from inside the product: there is no
admin session to call an endpoint with, no invite to send, no role to change.
`ops/restore_admin.py` is the way back, and it is deliberately narrow - it
refuses when the workspace already has an admin, so it can never be used to hand
out a second one, and it writes nothing without `--yes`.

The connection has to be able to read across workspaces. `tenants`, `users`,
`roles` and `audit_logs` are `ENABLE` + `FORCE` row level security, so a plain
application connection sees no rows and the script would report a workspace that
exists as missing. With no URL it uses the application's own cross-tenant session
(the one the workers use), which is the connection an operator has on the host.
Point it at a different credential when you have one:

```bash
# on the host that holds the database, using the app's own credentials
python crm_backend/ops/restore_admin.py --workspace 12 --email owner@example.com --yes

# or with an explicit connection that can read across workspaces
OPS_DATABASE_URL=postgresql://... python crm_backend/ops/restore_admin.py \
    --workspace 12 --email owner@example.com --yes
```

It prints the workspace, the user and the role before and after, and the audit row
it wrote. The audit row names `ops/restore_admin.py` as the actor with no user id,
because a server-side change should not look like a person's click, and it records
the old role, the new one and the reason. It also bumps the user's token version,
so any session still running on the old role is asked to sign in again.

Run it without `--yes` first if you want to see what it would do; it reports the
change and writes nothing.

## Runbook

**Once, when the project is created**

1. Postgres service, Backups tab: turn on daily, weekly and monthly. Enable PITR
   if the service runs the official image.
2. Documents volume, Backups tab: turn on the same three schedules. This one is
   not on by default and nothing else in this product protects those files.
3. Store a logical dump somewhere off Railway: `pg_dump --format=custom`, from a
   tunnel (`railway connect postgres --tunnel-only`) so the traffic is not billed
   as egress. Weekly is enough for a workspace this size; keep the last four.

**Monthly, fifteen minutes**

1. Take a fresh dump and restore it into a scratch database with
   `scripts/restore_drill.py`.
2. Run `scripts/verify_documents.py` against the restored database and the real
   document volume.
3. Write down how long the restore took. That number is what you tell a customer.

**When a document volume is lost**

1. Restore the newest volume backup from the Backups tab and Deploy.
2. If it is older than the database, run `scripts/verify_documents.py`: it lists
   the rows whose files are gone. Those are the customers to call.

**When the database is lost**

1. Restore the volume backup, or PITR to just before the incident if it is
   inside the window.
2. Re-run `ops/init-app-role.sh` against the restored database.
3. Run `scripts/restore_drill.py` against it, then `scripts/verify_documents.py`.
4. Point `DATABASE_URL` at the restored service and deploy.
