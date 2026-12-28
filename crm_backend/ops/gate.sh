#!/bin/bash
# The gate: pytest on a database of its own, in resumable slices, with the
# environment it needs.
#
# Three times now a run was lost to something that was not the code: two runs
# shared a database and deadlocked each other, one run had no Redis and reported
# five "test failures" that were counters nobody could increment, and one run was
# killed mid-flight when the sandbox restarted. Each time the gate reported
# something other than the truth about the tree, and each time it cost a full
# round to find that out.
#
# So this script owns its environment and its own progress:
#
#   * it starts Postgres and Redis if they are not answering, waits for both,
#     and reports ENV BROKEN - not a test failure - if either never comes up;
#   * it creates a database named for the sha of the tree under test, migrates
#     it, and reuses it on the next attempt at the same sha, so no run can
#     inherit another run's rows and a killed run resumes rather than restarts;
#   * it runs the suite in contiguous slices in file order - the same order one
#     big run uses - and marks each slice green as it finishes, so a kill costs
#     one slice, not the whole gate;
#   * it ends with one verdict line that separates the outcomes:
#         VERDICT DONE GREEN <sha> <n> passed
#         VERDICT DONE RED <sha> <n> failed <n> passed: <failing test ids>
#         VERDICT ENV BROKEN: <what was missing>
#         VERDICT INCOMPLETE <sha>: <green slices> of <slices> green so far
#
# Everything is overridable, because the binaries differ by box:
#   PGHOST PGPORT PGUSER PG_START_CMD REDIS_HOST REDIS_PORT REDIS_START_CMD
#   PYTHON APP_DB_USER APP_DB_PASSWORD GATE_PYTEST_ARGS GATE_CHUNKS
#   GATE_LOG GATE_RESULT GATE_STATE_DIR GATE_ENV_FILE GATE_PYTHONPATH
set -u -o pipefail

[ -n "${GATE_ENV_FILE:-}" ] && source "$GATE_ENV_FILE"

cd "$(dirname "$0")/.." || { echo "VERDICT ENV BROKEN: cannot find the backend directory" >&2; exit 2; }

# One gate at a time.
#
# Two gates sharing one Postgres produced thirty failures that were all noise -
# every one a test that reads database state, competing with another run doing
# the same thing. The cost was not the thirty failures: it was that a red
# verdict stopped meaning anything until somebody re-ran them by hand.
#
# The lock is taken before anything else touches the database, and a second
# attempt says so instead of starting. It is released when this process exits,
# including on a kill, because flock releases on the file descriptor closing.
GATE_LOCK=${GATE_LOCK:-/tmp/lyxa-gate.lock}
# The lock used to live at /tmp/northstar-gate.lock. A file left there by a
# killed run must not be able to wedge anything now: it is not the lock this
# script takes, so it is removed and forgotten rather than trusted.
rm -f /tmp/northstar-gate.lock 2>/dev/null || true
exec 9>"$GATE_LOCK"
if ! flock -n 9; then
    holder=$(cat "$GATE_LOCK" 2>/dev/null || true)
    echo "VERDICT ENV BROKEN: another gate is already running${holder:+ ($holder)}; not starting a second one" >&2
    exit 3
fi
echo "pid $$ started $(date -Iseconds)" >&9

BACKEND=$(pwd)
REPO=$(cd .. && pwd)
SHA=$(cd "$REPO" && git rev-parse --short HEAD)
BRANCH=$(cd "$REPO" && git rev-parse --abbrev-ref HEAD)
# shellcheck source=ops/gate_lib.sh
source "$BACKEND/ops/gate_lib.sh"

PGHOST=${PGHOST:-/tmp}
PGPORT=${PGPORT:-5432}
PGUSER=${PGUSER:-postgres}
PG_START_CMD=${PG_START_CMD:-}
REDIS_HOST=${REDIS_HOST:-127.0.0.1}
REDIS_PORT=${REDIS_PORT:-6379}
REDIS_START_CMD=${REDIS_START_CMD:-}
PYTHON=${PYTHON:-python3}
APP_USER=${APP_DB_USER:-crm_app}
APP_PASS=${APP_DB_PASSWORD:-crm_app_ci_password}
PYTEST_ARGS=${GATE_PYTEST_ARGS:-}
CHUNKS=${GATE_CHUNKS:-6}
LOG=${GATE_LOG:-/tmp/gate.log}
RESULT=${GATE_RESULT:-/tmp/gate-result.txt}
STATE=${GATE_STATE_DIR:-/tmp/gate-state}/$SHA-c$CHUNKS
WAIT_SECONDS=${GATE_WAIT_SECONDS:-90}

mkdir -p "$STATE"
: > "$LOG"
: > "$RESULT"


verdict() {  # verdict <line>
  echo "$1" | tee -a "$LOG" > "$RESULT"
  echo "SHA=$SHA TREE=$TREE_HASH BRANCH=$BRANCH" >> "$RESULT"
}

env_broken() {
  echo "ENV BROKEN: $1" | tee -a "$LOG" >&2
  verdict "VERDICT ENV BROKEN: $1"
  exit 2
}

# --- which tree is this? ----------------------------------------------------
# A verdict is a claim about a commit. The run that reported green against a sha
# whose working tree held uncommitted edits was measuring something else, and
# the branch kept a broken import that this gate would have caught on the right
# file. So: refuse to report anything about a tree that is not the commit.
read -r TREE_KIND TREE_HASH <<< "$(tree_state "$REPO")"
if [ "$TREE_KIND" != clean ]; then
  dirty=$(tree_dirty_files "$REPO")
  verdict "VERDICT DONE RED $SHA 0 failed 0 passed: these files are not in $SHA - $dirty. Commit or stash them, then run the gate again: a verdict about this tree would be a claim about a commit nobody can check out."
  exit 1
fi

wait_for() {  # wait_for <command...>
  local waited=0
  until "$@" >/dev/null 2>&1; do
    if [ "$waited" -ge "$WAIT_SECONDS" ]; then return 1; fi
    sleep 1; waited=$((waited + 1))
  done
  return 0
}

psql_admin() { psql "postgresql://$PGUSER@/$1?host=$PGHOST&port=$PGPORT" "${@:2}"; }

# --- Postgres ---------------------------------------------------------------
pg_answers() { [ "$(psql "postgresql://$PGUSER@/postgres?host=$PGHOST&port=$PGPORT" -tAc 'select 1' 2>/dev/null)" = "1" ]; }
if ! pg_answers; then
  [ -z "$PG_START_CMD" ] && env_broken "Postgres is not answering on $PGHOST:$PGPORT and no PG_START_CMD is set"
  bash -c "$PG_START_CMD" >> "$LOG" 2>&1
  wait_for pg_answers || env_broken "Postgres never answered on $PGHOST:$PGPORT after starting it"
fi

# --- Redis ------------------------------------------------------------------
redis_answers() {
  local reply
  reply=$( { exec 3<>"/dev/tcp/$REDIS_HOST/$REDIS_PORT"; } 2>/dev/null && printf 'PING\r\n' >&3 && head -c 7 <&3 ) 2>/dev/null
  [ "${reply#+PONG}" != "$reply" ]
}
if ! redis_answers; then
  [ -z "$REDIS_START_CMD" ] && env_broken "Redis is not answering on $REDIS_HOST:$REDIS_PORT and no REDIS_START_CMD is set (four rate-limit and idempotency tests fail without it, for reasons that are not the code)"
  bash -c "$REDIS_START_CMD" >> "$LOG" 2>&1
  wait_for redis_answers || env_broken "Redis never answered on $REDIS_HOST:$REDIS_PORT after starting it (four rate-limit and idempotency tests fail without it, for reasons that are not the code)"
fi

# --- gate databases nothing can resume --------------------------------------
# A green run drops its own database, a red run keeps its own on purpose, and a
# killed run leaves its own forever: sixty-four had piled up before anybody
# counted them, each a full migrated schema with customer-shaped rows in it. The
# sweep takes only what the decision in ops/gate_lib.sh allows - no state
# directory for that sha, older than the floor, and never the sha holding this
# lock - and it prints the row counts it destroys, so a sweep is auditable
# rather than a silent drop. A sweep that fails is not a gate failure: it is
# housekeeping, and the verdict is about the tree.
bash "$BACKEND/ops/sweep_gate_databases.sh" "$SHA" apply >> "$LOG" 2>&1 \
  || echo "sweep: the sweep did not run (see the log); this is not a gate failure" >> "$LOG"

# --- a database named for the tree under test -------------------------------
DB="crm_gate_${SHA}"
# A killed attempt leaves markers and a database with its rows in it. Continuing
# from that is how a resumed run reports a green about slices it did not re-run,
# and how two tests failed on rows a previous attempt left behind. A resume is a
# restart: drop the database, forget the markers, run every slice.
# The database is the evidence that survives a different chunk count: the state
# directory is named for the sha and the chunks, the database for the sha alone.
db_present=no
if psql_admin postgres -tAc "select 1 from pg_database where datname = '$DB'" | grep -q 1; then
  db_present=yes
fi
read -r RESUME_KIND _ <<< "$(resume_plan "$STATE" "$DB" "$db_present")"
if [ "$RESUME_KIND" = restart ]; then
  echo "resume is a restart: dropping $DB and the markers in $STATE, every slice runs again" >> "$LOG"
  psql_admin postgres -q -c "DROP DATABASE IF EXISTS $DB WITH (FORCE)" >> "$LOG" 2>&1 \
    || env_broken "could not drop $DB to restart a resumed run"
  # Every state directory for this sha goes with it. They name markers for a
  # database that no longer exists, and a run at another chunk count reading them
  # would call a restart a continuation - the same mistake, one layer out.
  rm -rf "${GATE_STATE_DIR:-/tmp/gate-state}/$SHA-c"* "$STATE"
  mkdir -p "$STATE"
fi
if ! psql_admin postgres -tAc "select 1 from pg_database where datname = '$DB'" | grep -q 1; then
  psql_admin postgres -q -c "CREATE DATABASE $DB" >> "$LOG" 2>&1 || env_broken "could not create $DB"
  FRESH_DB=1
else
  FRESH_DB=0
fi

export DATABASE_URL="postgresql://$PGUSER@/$DB?host=$PGHOST&port=$PGPORT"
unset PYTHONPATH
[ -n "${GATE_PYTHONPATH:-}" ] && export PYTHONPATH=$GATE_PYTHONPATH

if [ "$FRESH_DB" = 1 ] || [ ! -f "$STATE/migrated" ]; then
  "$PYTHON" -m alembic upgrade head >> "$LOG" 2>&1 || {
    verdict "VERDICT DONE RED $SHA 0 failed 0 passed: alembic upgrade head failed on $DB (see $LOG)"; exit 1; }
  APP_DB_USER=$APP_USER APP_DB_PASSWORD=$APP_PASS POSTGRES_DB=$DB PGHOST=$PGHOST PGPORT=$PGPORT POSTGRES_USER=$PGUSER \
    bash ops/init-app-role.sh >> "$LOG" 2>&1 || {
    verdict "VERDICT DONE RED $SHA 0 failed 0 passed: ops/init-app-role.sh failed on $DB (see $LOG)"; exit 1; }
  touch "$STATE/migrated"
fi

# --- the frontend builds ----------------------------------------------------
# The suite below is pytest, and pytest never loads a .tsx file. A TypeScript
# break therefore passed this gate twice in one day and only the eight-minute
# harness found it, which means this gate's green was claiming more than it
# checked - a check measuring something adjacent to its claim, which is the
# defect this file exists to stop making. The build is tens of seconds against
# twenty minutes, so it belongs in the fast check rather than the slow one.
FRONTEND=${GATE_FRONTEND:-$REPO/crm_frontend}
# The marker names the sources it built, not just the sha it built at. A marker
# left by an interrupted run used to say "the frontend is fine" about a tree
# that had since changed, so a broken import went straight to pytest and the
# gate never said "does not build" - the same defect as the original one, one
# layer down: a check measuring what happened rather than what is true.
frontend_fingerprint() {
  ( cd "$FRONTEND" 2>/dev/null && \
    find src eslint-rules eslint.config.js package.json tsconfig.json tsconfig.app.json \
      -type f 2>/dev/null | sort | xargs sha1sum 2>/dev/null | sha1sum | cut -d' ' -f1 )
}
if [ -f "$FRONTEND/package.json" ]; then
  FP=$(frontend_fingerprint)
  marker="$STATE/frontend-$FP.ok"
  if [ ! -f "$marker" ]; then
    echo "--- slice frontend: npm run build ---" >> "$LOG"
    if ! ( cd "$FRONTEND" && npm run build ) >> "$LOG" 2>&1; then
      verdict "VERDICT DONE RED $SHA 0 failed 0 passed: the frontend does not build (npm run build in crm_frontend, see $LOG)"
      exit 1
    fi
    # The typed lint rule is the guard for "a surface shows the transport's
    # words"; a rule nobody runs is not a guard, so it runs here beside the build.
    if ! ( cd "$FRONTEND" && npm run lint ) >> "$LOG" 2>&1; then
      verdict "VERDICT DONE RED $SHA 0 failed 0 passed: the frontend does not pass its lint (npm run lint in crm_frontend, see $LOG)"
      exit 1
    fi
    touch "$marker"
  fi
fi

# --- every control a person can press reaches an endpoint ------------------
# The complaint that started this: a logout button with nothing behind it, and
# no build that noticed. The inventory reads the frontend's own source and
# resolves each control to the api call its handler reaches; a control that
# reaches none needs a written reason, and a call to a route this app does not
# serve fails here. Seconds, no database, so it runs on every gate.
if [ -f "$FRONTEND/scripts/action-inventory.mjs" ]; then
  marker="$STATE/inventory-$SHA.ok"
  if [ ! -f "$marker" ]; then
    echo "--- slice inventory: every control reaches an endpoint ---" >> "$LOG"
    if ! ( cd "$FRONTEND" && node scripts/action-inventory.mjs --check ) >> "$LOG" 2>&1; then
      verdict "VERDICT DONE RED $SHA 0 failed 0 passed: a control reaches no endpoint, or one it reaches is not served (node scripts/action-inventory.mjs --check, see $LOG)"
      exit 1
    fi
    # The payload artifact is generated from the same source and committed. A
    # stale one means the bodies the frontend sends have moved and the schema
    # check is reading an old picture of them - a green about a tree that is not
    # this one, which is the failure the whole gate exists to stop.
    if ! ( cd "$FRONTEND" && node scripts/api-payloads.mjs --check ) >> "$LOG" 2>&1; then
      verdict "VERDICT DONE RED $SHA 0 failed 0 passed: the payload artifact is stale (cd crm_frontend && node scripts/api-payloads.mjs, see $LOG)"
      exit 1
    fi
    touch "$marker"
  fi
fi

# --- every string a person reads is plain and short ------------------------
# The copy check arrived as a script and reached zero once, by hand. A check
# nobody runs is a snapshot, not a rule: the next screen someone adds would
# quietly be the exception, and nothing would say so. It reads the frontend's
# own source and needs no database, so it belongs here beside the build.
# The marker is keyed on what the check reads, for the same reason the build
# marker is: a marker from a different tree would claim a green about a tree it
# never looked at.
copy_fingerprint() {
  ( cd "$FRONTEND" 2>/dev/null && \
    find src scripts/copy-check.mjs docs/copy-allow.json \
      -type f 2>/dev/null | sort | xargs sha1sum 2>/dev/null | sha1sum | cut -d' ' -f1 )
}
if [ -f "$FRONTEND/scripts/copy-check.mjs" ]; then
  CFP=$(copy_fingerprint)
  marker="$STATE/copy-$CFP.ok"
  if [ ! -f "$marker" ]; then
    echo "--- slice copy: every string a person reads is plain and short ---" >> "$LOG"
    if ! ( cd "$FRONTEND" && node scripts/copy-check.mjs ) >> "$LOG" 2>&1; then
      verdict "VERDICT DONE RED $SHA 0 failed 0 passed: a string a person reads is jargon, more than one sentence, or over the limit without a reason (node scripts/copy-check.mjs in crm_frontend, see $LOG)"
      exit 1
    fi
    touch "$marker"
  fi
fi

# --- the suite, in contiguous slices in file order --------------------------
if [ -n "$PYTEST_ARGS" ]; then
  read -r -a FILES <<< "$PYTEST_ARGS"
else
  mapfile -t FILES < <(find tests -name 'test_*.py' | sort)
fi
TOTAL=${#FILES[@]}
[ "$TOTAL" -eq 0 ] && env_broken "no test files found under tests/"

SLICE=$(( (TOTAL + CHUNKS - 1) / CHUNKS ))
# 201 files in slices of 6 is 34 slices, not 40: the last slices are empty and
# must not be counted, or a green run never reads green.
SLICES_ACTUAL=$(( (TOTAL + SLICE - 1) / SLICE ))
GREEN=0
FAILED_IDS=""
FAILED_COUNT=0
PASSED_COUNT=0
PENDING=""

# Every slice gets its own Redis database, for the same reason it gets its own
# Postgres one: the keys inside Redis are keyed by workspace id, and a workspace
# id is only unique inside one database. Two slices sharing Redis db 0 share the
# send-quota counter, the rate limits and the idempotency keys of whatever
# workspace happened to have the same id in the other slice - which is how
# test_two_campaigns_created_at_once_cannot_both_take_the_day came to fail in a
# chunk that had done nothing wrong. The keys are correct; the sharing was the bug.
for ((i = 0; i < CHUNKS; i++)); do
  start=$(( i * SLICE ))
  [ "$start" -ge "$TOTAL" ] && break
  slice=("${FILES[@]:start:SLICE}")
  marker="$STATE/slice-$i.ok"
  if [ -f "$marker" ]; then
    GREEN=$((GREEN + 1))
    continue
  fi

  echo "--- slice $i: ${#slice[@]} files ---" >> "$LOG"
  before=$(wc -c < "$LOG")
  TEST_DB_PER_RUN=0 \
  REDIS_DB=$i \
  RLS_APP_DATABASE_URL="postgresql://$APP_USER:$APP_PASS@/$DB?host=$PGHOST&port=$PGPORT" \
  APP_DB_USER=$APP_USER APP_DB_PASSWORD=$APP_PASS POSTGRES_USER=$PGUSER POSTGRES_DB=$DB PGHOST=$PGHOST PGPORT=$PGPORT \
    "$PYTHON" -m pytest -q -rf "${slice[@]}" >> "$LOG" 2>&1
  slice_exit=$?

  if [ "$slice_exit" -eq 0 ]; then
    touch "$marker"
    # This slice's own count, written beside its marker: a run that resumes
    # counts the slices an earlier invocation finished as well as its own. The
    # log of a resumed run holds only what this invocation printed, and summing
    # that alone reported 1,105 tests for a suite of 2,159.
    slice_count=$(tail -c +$((before + 1)) "$LOG" | grep -oE '[0-9]+ passed' | tail -1 | cut -d' ' -f1)
    printf '%s' "${slice_count:-}" > "$STATE/slice-$i.count"
    GREEN=$((GREEN + 1))
    continue
  fi

  # pytest -q prints a bare "FAILED" progress marker on its own line when a
  # long id wraps; counting those as failures reported two where there was one.
  ids=$(grep -E '^FAILED (tests/|/|[a-zA-Z0-9_]+/)' "$LOG" | sed -e 's/^FAILED //' -e 's/ - .*//')
  count=$(echo "$ids" | grep -c . )
  if [ "$count" -eq 0 ]; then
    # A collection or setup error leaves no FAILED line: name the slice, not a count.
    FAILED_IDS="${FAILED_IDS:+$FAILED_IDS, }slice $i (${slice[0]}...): collection or setup error"
    FAILED_COUNT=$((FAILED_COUNT + 1))
  else
    FAILED_IDS="${FAILED_IDS:+$FAILED_IDS, }$(echo "$ids" | paste -sd ',' - | sed 's/,/, /g')"
    FAILED_COUNT=$((FAILED_COUNT + count))
  fi
  PENDING="${PENDING:+$PENDING }$i"
done

# The suite's own count, summed per slice. It used to be the last "N passed"
# line in the whole log, which is the last slice's count: a run of 2,149 tests
# printed "3 passed" and called itself green. ops/count_slice_passes.sh also
# names any slice that reported no count instead of adding it as zero.
# Each slice's count lives beside its marker, so a resumed run counts the
# slices an earlier invocation finished too. A state directory from before this
# existed has markers with no counts: those are named as uncounted rather than
# guessed at, and the run that follows writes counts for every slice it runs.
PASSED_COUNT=0
COUNTED_SLICES=0
UNCOUNTED=""
for i in $(seq 0 $((SLICES_ACTUAL - 1))); do
  count_file="$STATE/slice-$i.count"
  if [ -f "$count_file" ] && [ -s "$count_file" ]; then
    PASSED_COUNT=$((PASSED_COUNT + $(cat "$count_file")))
    COUNTED_SLICES=$((COUNTED_SLICES + 1))
  else
    UNCOUNTED="${UNCOUNTED}${UNCOUNTED:+,}$i"
  fi
done
[ -n "$UNCOUNTED" ] || UNCOUNTED="-"
COUNT_NOTE=""
if [ "$UNCOUNTED" != "-" ]; then
  COUNT_NOTE=" from $COUNTED_SLICES of $SLICES_ACTUAL slices; slice(s) $UNCOUNTED have no count"
fi

{
  echo "DB=$DB"
  echo "SLICES=$SLICES_ACTUAL GREEN=$GREEN"
  echo "PASSED_SO_FAR=$PASSED_COUNT"
} >> "$RESULT"

# A floor under the number: a suite that suddenly runs fewer tests is a red flag
# wearing a green badge. The last green run on this branch is the reference, and
# a run below it refuses to call itself green rather than passing quietly.
HISTORY_DIR=${GATE_HISTORY_DIR:-/tmp/gate-history}
mkdir -p "$HISTORY_DIR"
HISTORY_FILE="$HISTORY_DIR/$(printf '%s' "$BRANCH" | tr '/' '-').count"
PREVIOUS_COUNT=$(cat "$HISTORY_FILE" 2>/dev/null || true)

# The floor only applies when every slice reported a count: an incomplete count
# is not evidence that tests stopped running, and treating it as one would turn
# a resumed run's honest gap into a false alarm.
if [ -z "$FAILED_IDS" ] && [ "$GREEN" -eq "$SLICES_ACTUAL" ] && [ "$UNCOUNTED" = "-" ] \
   && [ -n "$PREVIOUS_COUNT" ] && [ "$PASSED_COUNT" -lt "$PREVIOUS_COUNT" ]; then
  verdict "VERDICT SUSPECT $SHA: $PASSED_COUNT passed${COUNT_NOTE}, fewer than the $PREVIOUS_COUNT of the last green run on $BRANCH. Tests that stopped running are not tests that passed; see $LOG"
  exit 1
fi

if [ -z "$FAILED_IDS" ] && [ "$GREEN" -eq "$SLICES_ACTUAL" ]; then
  if [ "$UNCOUNTED" = "-" ]; then
    echo "$PASSED_COUNT" > "$HISTORY_FILE"
  fi
  verdict "VERDICT DONE GREEN $SHA $PASSED_COUNT passed${COUNT_NOTE}"
  psql_admin postgres -q -c "DROP DATABASE IF EXISTS $DB" >> "$LOG" 2>&1
  rm -rf "$STATE"
  exit 0
fi

if [ -n "$FAILED_IDS" ]; then
  # A red run keeps its database on purpose, because that is what somebody reads
  # to find out why it failed. This marker is how the sweep tells that database
  # apart from one a killed run left behind: both keep a state directory, and
  # without a marker the two are the same thing on disk.
  echo "red $(date -Iseconds)" > "$STATE/red"
  verdict "VERDICT DONE RED $SHA $FAILED_COUNT failed $PASSED_COUNT passed: $FAILED_IDS"
  exit 1
fi

verdict "VERDICT INCOMPLETE $SHA: $GREEN of $SLICES_ACTUAL slices green, database $DB kept, run again to resume"
exit 3
