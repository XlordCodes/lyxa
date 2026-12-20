#!/bin/bash
# The only way to push from this checkout.
#
# Git hooks cannot run in every environment - this sandbox sets
# core.hookspath=/dev/null in GIT_CONFIG_PARAMETERS, so a pre-push hook is dead
# here no matter what the repository says. The hook still matters for a normal
# clone; on a box like this one the guard has to live in the command instead of
# in somebody remembering to run it.
#
#   bash crm_backend/ops/push.sh <remote> <refspec> [more git push arguments]
#
# It runs the staleness check first and exits on a refusal, so a push that would
# fail the gate in twelve minutes fails here in five seconds. Everything after
# that is an ordinary git push, with the same arguments.
set -u -o pipefail

REPO=$(cd "$(dirname "$0")/../.." && pwd)
cd "$REPO" || exit 1

if ! bash "$REPO/crm_backend/ops/before_push.sh"; then
    echo "" >&2
    echo "not pushed: the staleness check refused it. Nothing left this machine." >&2
    exit 1
fi

echo ""
echo "staleness check passed, pushing"
exec git push "$@"
