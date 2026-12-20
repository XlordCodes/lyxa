#!/bin/bash
# The two comparisons that stop a wrong tree being merged.
#
# A gate run printed BRANCH=main while it was testing a feature branch, because
# the local checkout was sitting on main with the branch's commits on top. The
# merge was safe only because every push had named the branch explicitly, which
# is a habit and not a guard. So: the verdict has to name the branch being
# merged, and its sha and tree have to be the head being merged, or this says no.
#
#   bash ops/merge_check.sh <sha> <branch>
#
# Reads /tmp/gate-result.txt and /tmp/harness-verdict.txt, both written by the
# scripts beside this one. Exits 0 only when every comparison holds.
set -u -o pipefail

SHA=${1:-}
BRANCH=${2:-}
GATE_RESULT=${GATE_RESULT:-/tmp/gate-result.txt}
HARNESS_VERDICT=${HARNESS_VERDICT:-/tmp/harness-verdict.txt}

fail() { echo "MERGE REFUSED: $*" >&2; exit 1; }

[ -n "$SHA" ] || fail "say which sha is being merged: ops/merge_check.sh <sha> <branch>"
[ -n "$BRANCH" ] || fail "say which branch is being merged: ops/merge_check.sh <sha> <branch>"

[ -s "$GATE_RESULT" ] || fail "no gate verdict at $GATE_RESULT"
grep -q "VERDICT DONE GREEN $SHA " "$GATE_RESULT" \
    || fail "the gate did not report GREEN for $SHA: $(head -1 "$GATE_RESULT")"

gate_branch=$(sed -n 's/.*BRANCH=\([^ ]*\).*/\1/p' "$GATE_RESULT" | head -1)
gate_tree=$(sed -n 's/.*TREE=\([^ ]*\).*/\1/p' "$GATE_RESULT" | head -1)
[ -n "$gate_branch" ] || fail "the gate verdict does not say which branch it tested"
[ "$gate_branch" = "$BRANCH" ] \
    || fail "the gate tested branch '$gate_branch', not '$BRANCH' - the tree that was tested is not the tree being merged"

[ -s "$HARNESS_VERDICT" ] || fail "no harness verdict at $HARNESS_VERDICT"
harness_line=$(grep -E "^(green|red) " "$HARNESS_VERDICT" | tail -1)
[ -n "$harness_line" ] || fail "the harness verdict has no green or red line: $(head -1 "$HARNESS_VERDICT")"
case "$harness_line" in
    green*) ;;
    *) fail "the harness said: $harness_line" ;;
esac
set -- $harness_line
harness_sha=$2
harness_tree=$3
[ "$harness_sha" = "$SHA" ] || fail "the harness tested $harness_sha, not $SHA"
[ -n "$gate_tree" ] && [ "$harness_tree" = "$gate_tree" ] \
    || fail "the gate and the harness disagree about the tree: $gate_tree vs $harness_tree"

echo "MERGE OK: gate and harness both green on $SHA, tree $gate_tree, branch $BRANCH"
