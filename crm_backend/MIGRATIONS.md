# Migrations

The schema is owned by Alembic. `alembic upgrade head` is the only way a
database gets a schema; the application no longer calls `Base.metadata.create_all()`
at startup.

## One baseline

`alembic/versions/0001_baseline_baseline.py` is the entire current schema: every
table, index and foreign key from the models, the `pgvector` extension the
embeddings column needs, the `v_avg_response` view, and the tenant
row-level-security policies.

The 24 revisions that came before it were written one autogenerate at a time
while the schema was in flux. They never built a database from empty: the
revision meant to create `tenants` has an empty body, so the first revision that
referenced it failed, and the application covered for that by creating tables at
startup. They are gone.

Two things from the old chain are not carried over, on purpose:

- **The credential-encryption data migration.** It rewrote existing plaintext
  `resend_api_key` and `wa_access_token` values into Fernet tokens. A fresh
  database has no rows to rewrite, and the model properties encrypt on write, so
  the step could never do anything here.
- **The `tenant_id = 1` backfills.** They filled in rows that predated the
  column, which only ever existed in a development database.

## A fresh database

```bash
createdb crm_main
psql crm_main -c 'CREATE EXTENSION IF NOT EXISTS vector'   # or let the migration do it
cd crm_backend
DATABASE_URL=postgresql://... alembic upgrade head
```

Then create the application role, which is what makes the policies bite
(`ops/init-app-role.sh`), and point `DATABASE_URL` at it.

CI does exactly this on every pull request: the workflow builds the schema with
`alembic upgrade head` and then runs the full suite against it, so a revision
that cannot build a database from empty fails the build.

## An existing database from the old chain

Two paths. They are not equivalent.

### 1. Stamp, if the schema already matches (keeps the data)

Use this for a database that was built by the old chain plus
`create_all`, and is already at the current models.

```bash
cd crm_backend
# Take a dump first. Stamping is a metadata change, not a data change.
pg_dump -Fc "$DATABASE_URL" > before-baseline.dump

DATABASE_URL=... alembic stamp 0001_baseline
```

**This loses nothing, but it trusts you.** Alembic records the baseline as
applied without running it. If the schema does not in fact match the models,
nothing will tell you: run `alembic check` afterwards, which reports any
difference between the models and the database, and reconcile by hand before
going further.

### 2. Dump, rebuild, restore (authoritative, but the restore is on you)

Use this when the schema might not match, or when you want a database that was
genuinely produced by the migrations.

```bash
pg_dump --data-only --column-inserts "$DATABASE_URL" > data.sql

createdb crm_main_new
DATABASE_URL=postgresql://.../crm_main_new alembic upgrade head
psql crm_main_new < data.sql
```

**This loses nothing either, provided the restore succeeds** — but the restore
is where data is at risk. `--data-only` assumes the schema already matches, so
rows are inserted into tables whose columns are the current ones. If a column
was dropped or renamed along the way, that table's restore fails and you decide
what to do with the rows. The old chain contains no `DROP COLUMN` or rename, so
in practice it should apply cleanly; check the dump before you trust that.

The one path that does lose data is neither of these: running the old chain's
downgrades, or dropping the database to start clean. Neither is needed to move
to the baseline.

### Not supported

Running `alembic upgrade head` against a database that still has the old chain's
`alembic_version` row. Alembic will see a revision id that no longer exists and
stop. Stamp or rebuild first.
