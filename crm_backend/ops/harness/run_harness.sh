#!/bin/bash
# The harness job: the three checks that would have caught tonight's bugs.
#
#   1. sweep  - every GET route in the served schema, as the app role, on a
#               database built from the migrations. Any 5xx fails.
#   2. flows  - the routes a signed-out person uses: sessions, MFA enrol and
#               sign-in (code and recovery code), email verification with a
#               freshly minted token, import preview and commit.
#   3. screens- every main screen in a browser against the built frontend.
#
# It builds its own database and its own processes, so it is safe to run next to
# a development stack and leaves nothing behind. Exit code 0 only when all three
# pass, and every failure names the route or the screen.
#
# Usage: ops/harness/run_harness.sh   (needs postgres on /tmp, a venv at
# PYTHON, node and google-chrome; see docs/harness.md)
set -u -o pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
BACKEND="$REPO_ROOT/crm_backend"
FRONTEND="$REPO_ROOT/crm_frontend"
PYTHON="${PYTHON:-/tmp/venv311/bin/python}"
APP_DB_USER="${APP_DB_USER:-crm_app}"
APP_DB_PASSWORD="${APP_DB_PASSWORD:-crm_app_ci_password}"
PGHOST="${PGHOST:-/tmp}"
DB="harness_$(date +%s)"
API_PORT="${API_PORT:-8100}"
WEB_PORT="${WEB_PORT:-4180}"
LOG_DIR="${LOG_DIR:-/tmp/harness}"
mkdir -p "$LOG_DIR"

cleanup() {
  [ -n "${API_PID:-}" ] && kill "$API_PID" 2>/dev/null
  [ -n "${WEB_PID:-}" ] && kill "$WEB_PID" 2>/dev/null
  # Killing the wrapper does not kill the listener it started: API_PID is a
  # subshell and WEB_PID is npm, so uvicorn and vite outlive a plain kill and
  # the next phase finds the port held. Free our own ports by PID, and only for
  # a command line that names this harness's port, so a stack on another port is
  # left alone.
  for port in "$API_PORT" "$WEB_PORT"; do
    for pid in $(ss -ltnp 2>/dev/null | grep ":$port " | grep -oP 'pid=\K[0-9]+' | sort -u); do
      cmd=$(tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null)
      case "$cmd" in
        *"--port $port"*|*"--port=$port"*) kill -9 "$pid" 2>/dev/null ;;
      esac
    done
  done
  # Freeing the ports is part of the result, so it is said rather than assumed:
  # a green served by a process this run did not start is not a green.
  # A killed child needs a moment to exit and release its socket, so the check
  # waits for it rather than reporting a race as a leak.
  held=""
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    held=""
    for port in "$API_PORT" "$WEB_PORT"; do
      port_held "$port" && held="$held $port"
    done
    [ -z "$held" ] && break
    sleep 0.5
  done
  if [ -n "$held" ]; then
    echo "HARNESS FAILED: port(s)$held still held after this run exited" >&2
    exit 1
  fi
  echo "ok  ports free $API_PORT $WEB_PORT"
  psql "postgresql://postgres@/$DB?host=$PGHOST" -q -c "SELECT 1" >/dev/null 2>&1 || true
  psql "postgresql://postgres@/postgres?host=$PGHOST" -q -c "DROP DATABASE IF EXISTS $DB" 2>/dev/null
}
trap cleanup EXIT

fail() { echo "HARNESS FAILED: $*" >&2; exit 1; }

#: The run could not start because the machine is not ready - no database, no
#: ports, nothing to do with the tree. A distinct exit code, because "the
#: product is broken" and "Postgres was down" are different answers and the
#: verdict line is what somebody reads to decide whether to merge.
fail_env() { echo "HARNESS ENV BROKEN: $*" >&2; exit 3; }

# A port something else already holds is not ours to use.
#
# The harness builds its own database and its own processes so a run cannot
# inherit another run's state. A killed run broke that promise: its preview
# server outlived it, the next run's browser talked to the stale server, and the
# leads phase reported a create that never landed - a result about a process
# nobody started. Failing here says which port and whose problem it is, instead
# of adopting it and producing a result.
port_held() {
  # A connect that succeeds means something is listening. Bounded, because a
  # filtered port would otherwise hang the check.
  timeout 1 bash -c "exec 3<>/dev/tcp/127.0.0.1/$1" 2>/dev/null
}

for port in "$API_PORT" "$WEB_PORT"; do
  if port_held "$port"; then
    fail_env "a process from an earlier run still holds port $port; stop it and run again"
  fi
done

# What the frontend bundle was built from. A flag that says "reuse the build"
# is a promise somebody makes; this is a fact about the files. The leads phase
# failed for an hour on a bundle built three hours before the run because a
# runner script overwrote the caller's rebuild flag, so the phase that believed
# it was rebuilding reused a bundle that predated the copy it greps for.
frontend_source_hash() {
  # Every input that feeds the bundle, not a list of the ones somebody
  # remembered. index.html is the vite entry, public/ ships as-is, and the env
  # files vite reads bake VITE_* values into the code - any of them can change
  # while src stays still, and a hash over src alone would keep the harness
  # green on a bundle that does not contain the change.
  (
    cd "$FRONTEND" || exit 1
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
  )
}

dist_manifest() {
  # What the bundle actually is, not what it was built from. The source hash
  # proves the inputs have not moved; this proves the output is the output.
  # build-stamp.json is left out because it is the file being written.
  (
    cd "$FRONTEND" || exit 1
    find dist -type f ! -name build-stamp.json -print0 2>/dev/null \
      | sort -z | xargs -0 -r sha256sum | sha256sum | cut -d' ' -f1
  )
}

stamp_field() {
  # stamp_field <file> <field>
  sed -n "s/.*\"$2\": *\"\([^\"]*\)\".*/\1/p" "$1" 2>/dev/null
}

# The four settings alembic reads before any test runs. Checked here, by name,
# so a missing one is a sentence rather than a traceback from inside a migration.
MISSING=""
for name in ENCRYPTION_KEY JWT_SECRET_KEY WHATSAPP_APP_SECRET WHATSAPP_VERIFY_TOKEN; do
  [ -n "${!name:-}" ] || MISSING="$MISSING $name"
done
[ -z "$MISSING" ] || fail_env "missing environment:$MISSING"

# Every screen, passing or failing, leaves a picture with the run.
export SHOT_DIR="${SHOT_DIR:-$LOG_DIR/shots}"

echo "== database"
psql "postgresql://postgres@/postgres?host=$PGHOST" -q -c "CREATE DATABASE $DB" || fail_env "could not create $DB"
( cd "$BACKEND" && DATABASE_URL="postgresql://postgres@/$DB?host=$PGHOST" "$PYTHON" -m alembic upgrade head ) >"$LOG_DIR/migrate.log" 2>&1 \
  || { tail -20 "$LOG_DIR/migrate.log"; fail "alembic upgrade head"; }

echo "== app role"
APP_DB_USER="$APP_DB_USER" APP_DB_PASSWORD="$APP_DB_PASSWORD" POSTGRES_DB="$DB" PGHOST="$PGHOST" \
  POSTGRES_USER="${POSTGRES_USER:-postgres}" \
  bash "$BACKEND/ops/init-app-role.sh" >"$LOG_DIR/app-role.log" 2>&1 \
  || { tail -20 "$LOG_DIR/app-role.log"; fail "ops/init-app-role.sh"; }

echo "== seed"
APP_DATABASE_URL="postgresql://$APP_DB_USER:$APP_DB_PASSWORD@/$DB?host=$PGHOST" \
DATABASE_URL="postgresql://postgres@/$DB?host=$PGHOST" \
ADMIN_EMAIL="${ADMIN_EMAIL:-admin@example.com}" ADMIN_PASSWORD="${ADMIN_PASSWORD:-harness_local_password_1}" \
  "$PYTHON" "$BACKEND/ops/harness/seed.py" >"$LOG_DIR/seed.log" 2>&1 \
  || { tail -20 "$LOG_DIR/seed.log"; fail "harness seed"; }

# A process left on the port from an earlier run would be tested instead of the
# one this run starts, and its settings would be the old ones.
sleep 1

echo "== api on :$API_PORT as the app role"
# Development, and said out loud. The sweep reads /openapi.json to learn which
# routes to exercise, and production closes that door - correctly - so a harness
# stack left on the new production default reported a red sweep that was the
# harness's own posture and not the code. This stack is not a deployment: it is
# the thing that calls every route.
( cd "$BACKEND" && \
  DATABASE_URL="postgresql://$APP_DB_USER:$APP_DB_PASSWORD@/$DB?host=$PGHOST" \
  ENVIRONMENT=development \
  ENFORCE_DB_ROLE_SAFETY=false FILE_STORAGE_ALLOW_UNMOUNTED=true \
  BACKEND_CORS_ORIGINS='["http://127.0.0.1:4180","http://localhost:4180"]' \
  "$PYTHON" -m uvicorn app.main:app --port "$API_PORT" --log-level warning ) >"$LOG_DIR/api.log" 2>&1 &
API_PID=$!
for _ in $(seq 1 60); do
  curl -sf "http://127.0.0.1:$API_PORT/ops/health" >/dev/null && break
  sleep 1
done
curl -sf "http://127.0.0.1:$API_PORT/ops/health" >/dev/null || { tail -20 "$LOG_DIR/api.log"; fail "the API did not come up"; }

echo "== build the frontend"
STAMP="$FRONTEND/dist/build-stamp.json"
HEAD_SHA="$(git -C "$REPO_ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
NOW_HASH="$(frontend_source_hash)"
if [ "${HARNESS_REUSE_BUILD:-0}" = "1" ] && [ -f "$FRONTEND/dist/index.html" ]; then
  [ -f "$STAMP" ] || fail "reusing a build with no stamp: $STAMP is missing, so nothing can say which source the bundle came from. Run this phase with HARNESS_REUSE_BUILD=0 to rebuild it."
  BUILT_HASH="$(stamp_field "$STAMP" source_hash)"
  BUILT_SHA="$(stamp_field "$STAMP" sha)"
  BUILT_AT="$(stamp_field "$STAMP" built_at)"
  BUILT_MANIFEST="$(stamp_field "$STAMP" dist_manifest)"
  echo "   reusing the build from $BUILT_SHA built at $BUILT_AT (this checkout is $HEAD_SHA)"
  # The bundle itself, not just its inputs. A hand-edited dist that passes the
  # phases would otherwise be served and reported as this source.
  NOW_MANIFEST="$(dist_manifest)"
  if [ -n "$BUILT_MANIFEST" ] && [ "$BUILT_MANIFEST" != "$NOW_MANIFEST" ]; then
    fail "the built bundle has changed since it was built: dist does not match the manifest in $STAMP. Rebuild with HARNESS_REUSE_BUILD=0."
  fi
  if [ -z "$BUILT_MANIFEST" ]; then
    fail "the stamp has no bundle manifest, so nothing can say the dist is the one it built. Rebuild with HARNESS_REUSE_BUILD=0."
  fi
  if [ "$BUILT_HASH" != "$NOW_HASH" ]; then
    # Say which fact moved. Two shas in a line that claims a sha is the problem
    # invites the wrong reading when only a file changed.
    if [ -n "$BUILT_SHA" ] && [ "$BUILT_SHA" != "$HEAD_SHA" ]; then
      fail "the bundle predates this sha: dist was built from $BUILT_SHA at $BUILT_AT and this checkout is $HEAD_SHA. Rebuild with HARNESS_REUSE_BUILD=0."
    else
      fail "the bundle predates this source change: dist was built from $BUILT_SHA at $BUILT_AT, the sha is the same, and the frontend inputs have changed since. Rebuild with HARNESS_REUSE_BUILD=0."
    fi
  fi
else
  ( cd "$FRONTEND" && VITE_API_URL="http://127.0.0.1:$API_PORT/v1/api" npm run build ) >"$LOG_DIR/build.log" 2>&1 \
    || { tail -20 "$LOG_DIR/build.log"; fail "vite build"; }
  printf '{"sha": "%s", "built_at": "%s", "source_hash": "%s", "dist_manifest": "%s"}\n' \
    "$HEAD_SHA" "$(date -Is)" "$(frontend_source_hash)" "$(dist_manifest)" >"$STAMP"
  echo "   built from $HEAD_SHA at $(date -Is); stamp written to dist/build-stamp.json"
fi

echo "== serve the frontend on :$WEB_PORT"
# The project's own binary, not npx: on a clean runner npx will go looking for a
# package it does not have, and a preview that never starts is invisible until
# the first browser call fails with ERR_CONNECTION_REFUSED - which is exactly how
# the hosted harness failed, four fixes deep into its first real run.
VITE_BIN="$FRONTEND/node_modules/.bin/vite"
[ -x "$VITE_BIN" ] || fail "no vite at $VITE_BIN: run npm ci in crm_frontend first"
# --host 127.0.0.1, not the default. vite preview binds to "localhost", which on
# a GitHub runner resolves to ::1 first: the preview answers there and the probe
# below - and every browser call after it - asks 127.0.0.1 and gets nothing. The
# hosted harness failed with "the frontend preview did not answer on :4180 in
# 40s" for exactly that reason, with the preview's own line in its log reading
# Local: http://localhost:4180/.
( cd "$FRONTEND" && "$VITE_BIN" preview --host 127.0.0.1 --port "$WEB_PORT" --strictPort ) >"$LOG_DIR/web.log" 2>&1 &
WEB_PID=$!
WEB_UP=""
for _ in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:$WEB_PORT/" >/dev/null; then WEB_UP=1; break; fi
  sleep 1
done
if [ -z "$WEB_UP" ]; then
  # Say what happened rather than letting the next step report a refused
  # connection: the preview's own output is the only thing that explains it.
  tail -20 "$LOG_DIR/web.log" 2>/dev/null
  fail "the frontend preview did not answer on :$WEB_PORT in 40s"
fi

export API_BASE="http://127.0.0.1:$API_PORT"
export ADMIN_EMAIL="${ADMIN_EMAIL:-admin@example.com}"
export ADMIN_PASSWORD="${ADMIN_PASSWORD:-harness_local_password_1}"
export WEB_BASE="http://127.0.0.1:$WEB_PORT"
export MINT_CMD="DATABASE_URL=postgresql://postgres@/$DB?host=$PGHOST $PYTHON $BACKEND/ops/harness/mint_verify_token.py $ADMIN_EMAIL"

# The four checks, one phase each. A phase can be run on its own because the
# whole job outgrew a single two-minute slot in this sandbox: the stack takes
# about thirty-five seconds to build and the phases are twenty each, so four
# separate calls finish what one call cannot. `all` runs them in order.
status=0
PHASE="${HARNESS_PHASE:-all}"
run_phase() {
  case "$1" in
    sweep)
      echo "== sweep"
      "$PYTHON" "$BACKEND/scripts/smoke_sweep.py" sweep || status=1
      ;;
    flows)
      echo "== flows"
      "$PYTHON" "$BACKEND/scripts/smoke_sweep.py" flows || status=1
      ;;
    screens)
      echo "== screens"
      ( cd "$FRONTEND" && node scripts/click_through.mjs ) || status=1
      ;;
    invoices)
      # The invoice actions a screen alone cannot prove: moving an invoice to
      # another customer, and the trail row it leaves.
      echo "== the invoice actions"
      ( cd "$FRONTEND" && SHOT_DIR="$SHOT_DIR/invoices" node scripts/invoices_drive.mjs ) || status=1
      ;;
    leads)
      # The flows a screen alone cannot prove: a form that saves, an action that
      # asks before it fires, and a search result that lands on the record it
      # named. Driven as a person, with its own screenshots.
      echo "== the leads flow"
      ( cd "$FRONTEND" && SHOT_DIR="$SHOT_DIR/leads" node scripts/leads_drive.mjs ) || status=1
      ;;
    duplicates)
      # The merge dialog. Two identical buttons one click from an irreversible
      # fold: jsdom can prove the handler waits for the dialog, and only a
      # browser can show that the dialog is readable, names both records, and
      # leaves the pair alone when it is closed.
      echo "== the merge dialog"
      ( cd "$FRONTEND" && SHOT_DIR="$SHOT_DIR/duplicates" node scripts/duplicates_drive.mjs ) || status=1
      ;;
    deals)
      # The close dialog. Choosing a closed stage is one choice from a deal that
      # cannot be edited again, so the sentence that asks has to name the deal,
      # its value and what closing costs. Backing out has to leave the board
      # exactly as it was, which is what this checks.
      echo "== the deal close dialog"
      ( cd "$FRONTEND" && SHOT_DIR="$SHOT_DIR/deals" node scripts/deals_drive.mjs ) || status=1
      ;;
    imports)
      # The import table's words. The Outcome column is an expression over data,
      # so no reading of the source can see what it says; jsdom would not
      # populate the file input the way the page reads it; this is a real
      # browser with a real file, which is where the cell actually renders.
      echo "== the import table"
      ( cd "$FRONTEND" && SHOT_DIR="$SHOT_DIR/imports" node scripts/import_drive.mjs ) || status=1
      ;;
    *) fail "unknown HARNESS_PHASE $1 (sweep, flows, screens, duplicates, deals, invoices, leads, imports, all)" ;;
  esac
}

if [ "$PHASE" = "all" ]; then
  for one in sweep flows screens duplicates deals invoices leads imports; do run_phase "$one"; done
else
  run_phase "$PHASE"
fi

if [ "$status" -ne 0 ]; then
  echo "HARNESS FAILED: see the lines above; logs in $LOG_DIR" >&2
  exit 1
fi
echo "HARNESS PASSED${PHASE:+ ($PHASE)}"
