#!/bin/bash
# Point git at the hooks in this repository, so the pre-push check cannot be
# forgotten. Git hooks in .git/hooks are not shared and are off in this
# checkout (core.hooksPath was /dev/null), which is exactly why the staleness
# checks kept being missed: the rule lived in somebody's discipline.
#
#   bash crm_backend/ops/install_hooks.sh
#
# Sets core.hooksPath to .githooks at the repository root and makes the one hook
# executable. Safe to run twice.
set -eu
REPO=$(cd "$(dirname "$0")/../.." && pwd)
cd "$REPO"
mkdir -p .githooks
cat > .githooks/pre-push <<'HOOK'
#!/bin/bash
# Runs the staleness check before every push. A push of a tree whose generated
# files do not match their source is the failure this exists to prevent.
exec bash crm_backend/ops/before_push.sh
HOOK
chmod +x .githooks/pre-push
git config core.hooksPath .githooks
echo "hooks installed: core.hooksPath=$(git config core.hooksPath)"
