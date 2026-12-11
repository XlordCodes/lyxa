# Northstar CRM Microservice Ecosystem

**Northstar CRM** is an enterprise-grade, distributed customer relationship management ecosystem engineered with Python and FastAPI. The platform powers high-throughput omni-channel customer messaging (WhatsApp Cloud API integration), idempotent webhook processing, templated email delivery via Resend, and LLM-driven autonomous customer agent workflows.

---

## 1. System Architecture & Inter-Service Communication

The ecosystem combines **synchronous REST APIs** (FastAPI/HTTP) for user-facing and external client requests with an **asynchronous event-driven messaging layer** (Celery over Redis) for background job execution, webhook processing, and schedule management.

```mermaid
graph TD
    Client[Web Client / External API] -->|HTTP REST| API[CRM Backend API :8000]
    Meta[Meta WhatsApp Webhook] -->|HMAC Verified POST| API
    
    API -->|SQL/vector| DB[(PostgreSQL + pgvector :5433)]
    API -->|Publish Tasks| Redis[(Redis Broker/Cache :6379)]
    
    Beat[Celery Beat Scheduler] -->|Enqueue Periodic Jobs| Redis
    Redis -->|Consume Tasks| Worker[Celery Background Worker]
    
    Worker -->|Read/Write| DB
    Worker -->|HTTP Outbound| Resend[Resend Email API]
    Worker -->|HTTP Outbound| OpenAI[OpenAI / Cohere LLM API]
    Worker -->|HTTP Outbound| WA[WhatsApp Cloud API]
```

---

## 2. Service Catalog & Endpoint Directory

| Service Name | Container Name | Local Port | Internal Port | Primary Responsibility | Data Store / ORM | OpenAPI / Swagger Docs Path |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **CRM Backend API** | `crm_backend_api` | `8000` | `8000` | Synchronous REST endpoints, webhook ingestion, contacts CRUD, LLM facade | PostgreSQL (`pgvector`) via SQLAlchemy & Alembic | [`http://localhost:8000/docs`](http://localhost:8000/docs) (ReDoc: [`/redoc`](http://localhost:8000/redoc)) |
| **Celery Worker** | `crm_celery_worker` | N/A | N/A | Asynchronous task execution (email dispatch, AI replies, background webhooks) | Redis (`db 0`), PostgreSQL | N/A (Background Worker) |
| **Celery Beat** | `crm_celery_beat` | N/A | N/A | Recurring cron task orchestration and queue scheduling | Redis (`db 0`) | N/A (Scheduler) |
| **PostgreSQL Database** | `crm_postgres_db` | `5433` | `5432` | Relational CRM data store & vector embeddings (`ankane/pgvector`) | Disk volume (`postgres_data`) | N/A (Database Engine) |
| **Redis Cache & Queue** | `crm_redis` | `6379` | `6379` | Message broker for Celery queues and ephemeral cache layer | Disk volume (`redis_data`) | N/A (Broker Engine) |
| **CRM Frontend UI** | `crm_frontend` | `5173` | `5173` | Interactive Agent Dashboard & Customer Management Interface | Vite / React + TypeScript | N/A (Frontend Application) |

---

## 3. Local Development Setup Scripts

### Prerequisites
- Docker Engine 20.10+ & Docker Compose v2.0+
- Python 3.11+ (for non-containerized local execution/pytest)
- PostgreSQL client tools (`pg_dump`) on PATH for the backend suite. The schema
  tests compare the database against `alembic/expected_schema.sql`; without
  `pg_dump` they **fail** rather than skip, because a skip reported green for a
  comparison that never ran. `apt-get install -y postgresql-client`, or
  `brew install libpq` and add its `bin` to PATH.
- The test database must be at the latest revision before the suite runs:
  `cd crm_backend && DATABASE_URL=... alembic upgrade head`. The suite reads the
  schema the migrations build and does not build it for you.

### One-Touch Shell Bootstrap Script

Execute the following commands from the repository root to initialize environment variables, start the containerized stack, apply database schema migrations, and verify system health:

```bash
#!/usr/bin/env bash
set -euo pipefail

echo "==> 1. Setting up environment variables..."
if [ ! -f crm_backend/.env ]; then
    cp crm_backend/.env.example crm_backend/.env
    echo "Created crm_backend/.env from template. Please populate secrets."
fi

echo "==> 2. Bootstrapping Docker Compose stack..."
cd crm_backend
docker compose down -v --remove-orphans
docker compose up -d --build

echo "==> 3. Awaiting Database readiness..."
docker compose exec db pg_isready -U postgres -d crm_main -h localhost || sleep 3

echo "==> 4. Executing Database Migrations (Alembic)..."
docker compose exec app alembic upgrade head

echo "==> 5. Verifying system health..."
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8000/docs

echo "==> Setup Complete! FastAPI Swagger UI available at http://localhost:8000/docs"
```

### Windows PowerShell Bootstrap Script

```powershell
# Set error action
$ErrorActionPreference = "Stop"

Write-Host "==> 1. Checking Environment File..." -ForegroundColor Cyan
If (!(Test-Path "crm_backend\.env")) {
    Copy-Item "crm_backend\.env.example" "crm_backend\.env"
    Write-Host "Created crm_backend\.env from template." -ForegroundColor Yellow
}

Write-Host "==> 2. Starting Docker Services..." -ForegroundColor Cyan
Set-Location "crm_backend"
docker compose up -d --build

Write-Host "==> 3. Running Database Migrations..." -ForegroundColor Cyan
Start-Sleep -Seconds 5
docker compose exec app alembic upgrade head

Write-Host "==> Setup Complete! App live at http://localhost:8000/docs" -ForegroundColor Green
```

---

## 4. Operational Troubleshooting & Gotchas

### Database Initialization & Race Conditions

* **Container Readiness vs. Database Engine Startup**:
  * *Issue*: FastAPI application or Alembic migration fails immediately upon `docker compose up` with `ConnectionRefusedError` or `OperationalError: could not connect to server`.
  * *Root Cause*: Docker container status `running` only indicates the Linux process started, not that PostgreSQL is accepting connections or has completed internal socket initialization.
  * *Resolution*: Ensure `docker-compose.yml` utilizes explicit `healthcheck` declarations for the `db` service (`pg_isready -U ${POSTGRES_USER}`) and configures API service dependencies with `depends_on: db: condition: service_healthy`.

* **Alembic Concurrent Migration Lock Contention**:
  * *Issue*: Launching multiple API replicas or background workers simultaneously during startup causes Alembic schema migration failures or `LockNotAvailable` deadlocks on `alembic_version`.
  * *Root Cause*: Multiple instances attempting to execute `alembic upgrade head` in parallel compete for transactional DDL locks.
  * *Resolution*: Decouple migration execution from service process boot commands. Run migrations strictly via a single entrypoint script or an isolated ephemeral initialization container (`docker compose exec app alembic upgrade head`) prior to scaling worker replicas.

* **A database created before the squashed baseline cannot migrate**:
  * *Issue*: `alembic upgrade head` stops with
    `Can't locate revision identified by '0003_roles_backfill'` (or another
    revision id that does not exist in `crm_backend/alembic/versions/`).
  * *Root Cause*: The migration history was squashed into one baseline
    revision (`0001_baseline`). A database that was built by the older chain
    still carries the old revision id in `alembic_version`, and no revision by
    that name exists any more, so alembic refuses to run anything. The schema
    itself is usually fine; only the bookmark is stale.
  * *Resolution*: Record what the database already contains, then apply the
    revisions after the baseline:

    ```bash
    # from crm_backend/
    alembic stamp 0001_baseline
    alembic upgrade head
    ```

    Stamp only after checking that the live schema really matches the
    baseline (`crm_backend/alembic/expected_schema.sql` is the dump it must
    produce). Stamping tells alembic to trust the database instead of building
    it, so stamping a schema that does not match skips the statements that
    would have fixed it. `alembic/env.py` refuses to run on an unknown stamp
    and prints these same instructions instead of dying with the raw error.

* **Port Conflict on Host (Port 5432 vs 5433)**:
  * *Issue*: Local PostgreSQL installation on the host machine conflicts with the Docker container.
  * *Resolution*: The local Docker Compose configuration maps PostgreSQL host port `5433` to internal container port `5432`. Ensure `DATABASE_URL` within container networking references host `db:5432`, whereas local host applications/pytest connect to `localhost:5433`.

* **Celery Worker Sync & Hot-Reload Lag**:
  * *Issue*: Tasks executed by `crm_celery_worker` do not reflect recent codebase edits.
  * *Root Cause*: Unlike Uvicorn (`--reload`), standard Celery worker processes do not automatically restart on file changes.
  * *Resolution*: Restart worker containers after code changes using `docker compose restart celery_worker`, or run Celery locally with `watchfiles` in development mode.
## 5. Operations

### Checking that the migrations still build the expected schema

`crm_backend/alembic/versions/` holds one squashed revision, and
`crm_backend/alembic/expected_schema.sql` is the schema it must produce - a
`pg_dump --schema-only` of the database built by the chain it replaced, proven
identical before those revisions were deleted.

```bash
cd crm_backend
DATABASE_URL=... python scripts/verify_schema.py
```

It builds a throwaway database with `alembic upgrade head`, dumps it, and diffs
the dump against the checked-in file; any difference fails. The suite runs the
same comparison against the database it is testing (`pg_dump` on PATH; it fails,
not skips, if the client tools are missing). Edit the squashed migration and you either
refresh the artifact deliberately or the build tells you that you changed the
schema.

### Merging conversations split by phone spelling (manual, dry run first)

Before phone normalisation landed, `conversations.customer_number` stored
whatever the client sent, so one customer could own several threads:
`+91 99999 00011`, `+919999900011` and `919999900011` were three conversations in
the inbox. Nothing in the application merges them, and nothing should: merging
rewrites which conversation a message belongs to, and that is a decision about
someone's history.

`crm_backend/scripts/merge_split_conversations.py` does it as a separate step:

```bash
cd crm_backend
DATABASE_URL=... python scripts/merge_split_conversations.py            # dry run, writes nothing
DATABASE_URL=... python scripts/merge_split_conversations.py --tenant 7 # one workspace
DATABASE_URL=... python scripts/merge_split_conversations.py --apply    # merge
```

* **Dry run by default.** Without `--apply` it prints, for every workspace and
  normalised number with more than one conversation, which conversation it would
  keep, which it would merge away, and how many messages each holds. It writes
  nothing.
* **Idempotent, like the roles backfill.** After a merge there is one
  conversation per workspace and number, so a second run reports nothing to do.
  Each group is a single transaction: move the messages, delete the emptied
  conversation, commit. An interrupted run leaves that group untouched.
* **It refuses to lose history.** If messages still point at a conversation it
  is about to delete, it rolls back and stops instead of deleting them.
* **Run it once, deliberately.** It is not wired into startup, a migration or a
  scheduled task. Read the dry run before you pass `--apply`.
