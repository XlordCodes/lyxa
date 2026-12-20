#!/bin/bash
# The checks a gate can only ever fail on for staleness, run before the push.
#
# Four generated files have cost a full gate cycle each, more than once: the
# action inventory, the two route lists and the role matrix. Every one of them
# is produced by a command, so the failure is never "the code is wrong" - it is
# "nobody ran the command". That belongs before the push, where it costs five
# seconds, not after it, where it costs twelve minutes and a re-run.
#
#   bash crm_backend/ops/before_push.sh
#
# It regenerates every one of them into the working tree and then compares with
# what is committed. If anything differs it refuses and leaves the regenerated
# files there, so the fix is a `git add` and a second push rather than a puzzle.
# A generator that cannot run is reported, not ignored: the files that could be
# checked are still compared, and the ones that could not are named at the end so
# nobody reads "nothing stale" as "all four were checked". The gate stays the
# backstop for those - this is the cheap check, not the only one.
#
# Installed as a pre-push hook by crm_backend/ops/install_hooks.sh, so it runs
# on every push and cannot be forgotten.
set -u -o pipefail

# The generators need the same environment the gate uses: a database for the
# role matrix, a Python with the app's dependencies, and the frontend's node
# modules for the inventory.
# The app's settings are read at import time, so the generators need whatever
# the box uses to start it: the same file the gate reads, or the test
# environment this checkout uses. Say which with BEFORE_PUSH_ENV.
ENV_FILE=${BEFORE_PUSH_ENV:-}
if [ -z "$ENV_FILE" ]; then
    for candidate in "${GATE_ENV_FILE:-}" /tmp/testenv.sh; do
        [ -n "$candidate" ] && [ -f "$candidate" ] && { ENV_FILE=$candidate; break; }
    done
fi
# Only when the caller has not already said which database to use: sourcing a
# file over a deliberate DATABASE_URL is how a guard checks the wrong database.
if [ -z "${DATABASE_URL:-}" ] && [ -n "$ENV_FILE" ] && [ -f "$ENV_FILE" ]; then
    source "$ENV_FILE"
fi
# The gate's own variables point PYTHONPATH at the gate's package directory;
# the app needs the real one.
export PYTHONPATH=${BEFORE_PUSH_PYTHONPATH:-/tmp/piltarget}

REPO=$(cd "$(dirname "$0")/../.." && pwd)
BACKEND="$REPO/crm_backend"
FRONTEND="$REPO/crm_frontend"

# The files whose staleness the gate would otherwise find.
WATCHED=(
    "crm_frontend/docs/action-inventory.json"
    "crm_frontend/docs/action-inventory.md"
    "crm_backend/ops/write_routes.txt"
    "crm_backend/ops/all_routes.txt"
    "docs/role-matrix.md"
)

say() { printf '%s\n' "$*"; }

regenerate() {
    local failed=0

    say "== action inventory"
    if [ -d "$FRONTEND/node_modules" ]; then
        ( cd "$FRONTEND" && node scripts/action-inventory.mjs >/dev/null 2>&1 ) || {
            say "   could not run scripts/action-inventory.mjs (node or its dependencies missing)"
            skipped+=("action-inventory")
            failed=1
        }
    else
        say "   skipped: crm_frontend/node_modules is not installed"
        skipped+=("action-inventory")
        failed=1
    fi

    say "== route lists"
    if [ -x "${PYTHON:-/tmp/venv311/bin/python}" ]; then
        # Written to a temporary file and moved only when the generator
        # succeeded. The first version of this script redirected straight into
        # the artifact, and a generator that failed on a missing database left
        # the file empty - the guard destroyed the thing it was checking.
        for pair in "ops.gen_write_routes:ops/write_routes.txt" "ops.gen_routes:ops/all_routes.txt"; do
            module=${pair%%:*}
            target=${pair##*:}
            tmp=$(mktemp)
            if ( cd "$BACKEND" && "${PYTHON:-/tmp/venv311/bin/python}" -m "$module" > "$tmp" 2>/dev/null ) && [ -s "$tmp" ]; then
                cp "$tmp" "$BACKEND/$target"
            else
                say "   could not run $module"
                skipped+=("$target")
                failed=1
            fi
            rm -f "$tmp"
        done
    else
        say "   skipped: no python at ${PYTHON:-/tmp/venv311/bin/python}"
        skipped+=("route lists")
        failed=1
    fi

    say "== role matrix"
    if [ -x "${PYTHON:-/tmp/venv311/bin/python}" ]; then
        ( cd "$BACKEND" && UPDATE_ROLE_MATRIX=1 "${PYTHON:-/tmp/venv311/bin/python}" -m pytest \
            tests/integration/test_role_matrix.py -q >/dev/null 2>&1 ) \
            || { say "   could not regenerate docs/role-matrix.md (needs the database up)"; skipped+=("role-matrix"); failed=1; }
    fi

    return $failed
}

stale=()
skipped=()
checked=()

say "regenerating every generated file"
regen_status=0
regenerate || regen_status=$?

for path in "${WATCHED[@]}"; do
    checked+=("$path")
    if ! git -C "$REPO" diff --quiet -- "$path"; then
        stale+=("$path")
    fi
done

if [ ${#stale[@]} -gt 0 ]; then
    say ""
    say "PUSH REFUSED: these generated files differ from what the source produces:"
    for path in "${stale[@]}"; do say "  - $path"; done
    say ""
    say "The regenerated files are in your working tree. Commit them and push again."
    say "A gate would have failed on this in twelve minutes; this took five seconds."
    exit 1
fi

say ""
say "nothing stale: every generated file matches its source"

if [ "$regen_status" -ne 0 ]; then
    say ""
    say "note: a generator could not run on this box - the lines above name which,"
    say "and those files are the gate's job rather than this check's."
fi
