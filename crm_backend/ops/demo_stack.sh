#!/bin/bash
# Bring the demo stack up, in one command, from a clean machine.
#
# Everything a person needs to look at this product used to be done by hand:
# grant the app role on crm_demo, seed an admin whose password nobody knew, build
# the bundle with an API base, serve it, and remember that the page has to be
# opened at localhost and not 127.0.0.1 or the browser drops every API call on
# CORS. That is five steps of tribal knowledge, and a product nobody can bring up
# is a product nobody can look at.
#
# Each step either succeeds or stops the script with its name, so a failure says
# which one and not "something went wrong".
#
# Usage: ops/demo_stack.sh [up|down|status]
set -u -o pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKEND="$REPO_ROOT/crm_backend"
FRONTEND="$REPO_ROOT/crm_frontend"
DB=${DEMO_DB:-crm_demo}
API_PORT=${API_PORT:-8000}
WEB_PORT=${WEB_PORT:-4173}
PGDATA=${PGDATA:-/tmp/pgdata}
PGBIN=${PGBIN:-/tmp/pgsql16/bin}
PYTHON=${PYTHON:-/tmp/venv311/bin/python}
APP_DB_USER=${APP_DB_USER:-crm_app}
APP_DB_PASSWORD=${APP_DB_PASSWORD:-crm_app_ci_password}
ADMIN_EMAIL=${ADMIN_EMAIL:-admin@example.com}
ADMIN_PASSWORD=${ADMIN_PASSWORD:-harness_local_password_1}
RUN_DIR=/tmp/demo-stack
# The API needs the same secrets the tests use. Without them uvicorn refuses to
# start and the failure reads like "the API did not answer", which is true and
# useless - so take them from the environment file when it is there.
if [ -f /tmp/testenv.sh ]; then . /tmp/testenv.sh; fi
# PIL is built for 3.11 and lives outside the venv's site-packages; the API
# imports it through file_store, so without this the process dies on import.
export PYTHONPATH="${PYTHONPATH:-/tmp/piltarget}"
mkdir -p "$RUN_DIR"

step() { echo "== $*"; }
die() { echo "FAILED: $*" >&2; exit 1; }

up() {
  step "postgres"
  if ! "$PGBIN/pg_ctl" status -D "$PGDATA" >/dev/null 2>&1; then
    rm -f "$PGDATA/postmaster.pid"
    "$PGBIN/pg_ctl" start -D "$PGDATA" -l /tmp/pg.log \
      -o "-p 5432 -k /tmp -c listen_addresses=127.0.0.1 -c shared_buffers=128MB" >/dev/null 2>&1 \
      || die "postgres would not start; see /tmp/pg.log"
  fi
  "$PGBIN/psql" -h /tmp -U postgres -d "$DB" -tAc "select 1" >/dev/null 2>&1 \
    || die "database $DB does not answer; create it and run alembic upgrade head"

  step "redis stand-in"
  if ! pgrep -f miniredis.py >/dev/null; then
    setsid nohup /tmp/venv/bin/python /tmp/miniredis.py 6379 >/tmp/miniredis.log 2>&1 &
    sleep 1
  fi

  step "app role grants on $DB"
  ( cd "$BACKEND" && APP_DB_USER="$APP_DB_USER" APP_DB_PASSWORD="$APP_DB_PASSWORD" \
      POSTGRES_DB="$DB" PGHOST=/tmp PGPORT=5432 POSTGRES_USER=postgres \
      bash ops/init-app-role.sh ) >"$RUN_DIR/app-role.log" 2>&1 \
    || die "ops/init-app-role.sh against $DB; see $RUN_DIR/app-role.log"

  step "seed the admin, with a password this script knows"
  ( cd "$BACKEND" && DATABASE_URL="postgresql://postgres@/$DB?host=/tmp" \
      APP_DATABASE_URL="postgresql://$APP_DB_USER:$APP_DB_PASSWORD@/$DB?host=/tmp" \
      ADMIN_EMAIL="$ADMIN_EMAIL" ADMIN_PASSWORD="$ADMIN_PASSWORD" \
      PYTHONPATH="$BACKEND" "$PYTHON" ops/harness/seed.py ) >"$RUN_DIR/seed.log" 2>&1
  # seed.py reuses an existing admin and leaves its old password, so the password
  # this script promises is set here, whatever the row held before.
  ( cd "$BACKEND" && DATABASE_URL="postgresql://postgres@/$DB?host=/tmp" \
      PYTHONPATH="$BACKEND" ADMIN_EMAIL="$ADMIN_EMAIL" ADMIN_PASSWORD="$ADMIN_PASSWORD" \
      "$PYTHON" - <<'PY' ) >>"$RUN_DIR/seed.log" 2>&1 || die "setting the admin password; see $RUN_DIR/seed.log"
import os
from sqlalchemy import create_engine, text
from app.authentication.hashing import hash_password
engine = create_engine(os.environ["DATABASE_URL"])
with engine.begin() as conn:
    conn.execute(
        text("update users set hashed_password = :h where email = :e"),
        {"h": hash_password(os.environ["ADMIN_PASSWORD"]), "e": os.environ["ADMIN_EMAIL"]},
    )
print("admin password set")
PY

  step "build the frontend with an API base, and stamp it"
  ( cd "$FRONTEND" && VITE_API_URL="http://localhost:$API_PORT/v1/api" npm run build ) \
    >"$RUN_DIR/build.log" 2>&1 || die "vite build; see $RUN_DIR/build.log"
  # The harness refuses to reuse a bundle it cannot attribute. A hand-built dist
  # without this file cost a run its verdict once, so the stamp is written here
  # in the same shape run_harness.sh writes it, and its absence is fatal.
  # The stamp is written the way ops/harness/run_harness.sh writes it: the sha,
  # a hash of the SOURCE the bundle came from, and a manifest of the bundle
  # itself. Putting the bundle hash in source_hash (as this did) made a bundle
  # this script had just built look stale to a harness run that reused it.
  ( cd "$FRONTEND" || exit 1
    sha="$(git -C "$REPO_ROOT" rev-parse --short HEAD)"
    source_hash="$(
      {
        find src public -type f -print0 2>/dev/null | sort -z | xargs -0 -r sha256sum
        sha256sum index.html package.json package-lock.json \
          vite.config.ts vitest.config.ts tsconfig.json tsconfig.app.json \
          tsconfig.node.json 2>/dev/null
        for env_file in .env .env.local .env.development .env.development.local \
          .env.production .env.production.local; do
          [ -f "$env_file" ] && sha256sum "$env_file"
        done
      } | sha256sum | cut -d" " -f1
    )"
    manifest="$(find dist -type f ! -name build-stamp.json -print0 | sort -z | xargs -0 -r sha256sum | sha256sum | cut -d' ' -f1)"
    printf '{"sha": "%s", "built_at": "%s", "source_hash": "%s", "dist_manifest": "%s"}\n' \
      "$sha" "$(date -Is)" "$source_hash" "$manifest" > dist/build-stamp.json
  ) || die "writing dist/build-stamp.json"
  [ -f "$FRONTEND/dist/build-stamp.json" ] || die "dist/build-stamp.json is missing after the build"

  step "api on :$API_PORT"
  pkill -f "uvicorn app.main:app --port $API_PORT" 2>/dev/null
  ( cd "$BACKEND" && \
    BACKEND_CORS_ORIGINS="[\"http://localhost:$WEB_PORT\",\"http://127.0.0.1:$WEB_PORT\"]" \
    DATABASE_URL="postgresql://postgres@/$DB?host=/tmp" \
    FILE_STORAGE_ALLOW_UNMOUNTED=true ENFORCE_DB_ROLE_SAFETY=false PYTHONPATH="$BACKEND:/tmp/piltarget" \
    setsid nohup "$PYTHON" -m uvicorn app.main:app --port "$API_PORT" --log-level warning \
      >"$RUN_DIR/uvicorn.log" 2>&1 & )

  step "web on :$WEB_PORT"
  pkill -f "vite preview --port $WEB_PORT" 2>/dev/null
  ( cd "$FRONTEND" && setsid nohup npx vite preview --port "$WEB_PORT" --strictPort \
      >"$RUN_DIR/vite.log" 2>&1 & )

  for _ in $(seq 1 40); do curl -sf "http://localhost:$API_PORT/ops/health" >/dev/null && break; sleep 0.5; done
  for _ in $(seq 1 40); do curl -sf "http://localhost:$WEB_PORT/" >/dev/null && break; sleep 0.5; done
  curl -sf "http://localhost:$API_PORT/ops/health" >/dev/null || die "the API did not answer on :$API_PORT; see $RUN_DIR/uvicorn.log"
  curl -sf "http://localhost:$WEB_PORT/" >/dev/null || die "the web app did not answer on :$WEB_PORT; see $RUN_DIR/vite.log"

  cat <<EOF

Demo stack up.
  web   http://localhost:$WEB_PORT     (use localhost, not 127.0.0.1: the API base is
                                        baked into the bundle and CORS matches localhost)
  api   http://localhost:$API_PORT
  admin $ADMIN_EMAIL / $ADMIN_PASSWORD

If the workspace is over its seat limit, an invite is refused by the seat check -
that is the product working. Move the plan up in the database to demo an invite.
EOF
}

down() {
  pkill -f "uvicorn app.main:app --port $API_PORT" 2>/dev/null && echo "api stopped" || echo "api was not running"
  pkill -f "vite preview --port $WEB_PORT" 2>/dev/null && echo "web stopped" || echo "web was not running"
}

status() {
  echo "api: $(curl -s -o /dev/null -w '%{http_code}' http://localhost:$API_PORT/ops/health)"
  echo "web: $(curl -s -o /dev/null -w '%{http_code}' http://localhost:$WEB_PORT/)"
  echo "limits: $(curl -s http://localhost:$API_PORT/ops/limits)"
}

case "${1:-up}" in
  up) up ;;
  down) down ;;
  status) status ;;
  *) echo "usage: $0 [up|down|status]" >&2; exit 2 ;;
esac
