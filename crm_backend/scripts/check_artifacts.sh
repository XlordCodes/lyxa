#!/usr/bin/env bash
# The three checks that fail ten minutes into CI when a generated file is stale.
#
# Run this before a push that touches routes, models or migrations:
#
#   DATABASE_URL=... RLS_APP_DATABASE_URL=... [PYTHON=/path/to/venv/bin/python] \
#       bash scripts/check_artifacts.sh
#
# It exists because four pushes in a row went red on bookkeeping rather than on
# product code: a route added without regenerating docs/role-matrix.md, an index
# added without declaring it on the model, and a schema artifact dumped from a
# database that had been migrated incrementally instead of built from scratch.
# Every one of them would have failed here in a few seconds.
#
# It also prints the two versions that decide whether a schema diff is real: the
# server and the pg_dump client. A dump taken by a different client than the one
# that generated alembic/expected_schema.sql differs in boring ways that look
# like a schema change.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1

echo "server:  $(psql "$DATABASE_URL" -tAc 'show server_version' 2>/dev/null || echo 'unknown')"
echo "pg_dump: $(pg_dump --version 2>/dev/null || echo 'not installed')"
echo "artifact: $(head -1 alembic/expected_schema.sql 2>/dev/null | sed 's/^-- //') (versions are stripped by the normaliser)"
echo

status=0
run() {
    local name="$1"; shift
    echo "== $name"
    if ! "${PYTHON:-python}" -m pytest "$@" -q; then
        status=1
    fi
    echo
}

run "role matrix matches the routes" tests/integration/test_role_matrix.py
run "migrations match the models" tests/integration/test_schema_matches_models.py
run "migrations match the artifact" tests/integration/test_schema_matches_expected.py

if [ "$status" -ne 0 ]; then
    cat <<'TEXT'
One of the generated files is stale. What to do:

  role matrix   UPDATE_ROLE_MATRIX=1 python -m pytest tests/integration/test_role_matrix.py
                then commit docs/role-matrix.md - it lives at the repository root,
                not under crm_backend, which is how it got left out of a commit.

  models        declare the index or column on the model, or write the migration
                the model needs. Do not edit the artifact to match the database.

  artifact      build a database with `alembic upgrade head` alone, dump it with
                the pg_dump version CI uses, normalise with scripts/schema_normalise.py,
                and commit the result. A dump from a database that was migrated
                incrementally describes a database CI never builds.
TEXT
fi

exit "$status"
