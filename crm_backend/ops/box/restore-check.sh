#!/bin/bash
#
# The weekly check that the backup is a backup and not a folder of files.
#
# Run from cron once a week (ops/box/install.sh writes the crontab). An
# unverified backup is a hope: restic can hold a snapshot that will not restore,
# and a dump can restore into a database that is missing a table the application
# needs. So this does three things, in the order that fails fastest first:
#
#   1. restic check with a slice of the data read back, which proves the
#      repository is intact rather than merely present.
#   2. restores the newest snapshot's dump into a scratch database and compares
#      row counts against the live one, table by table, so a dump that lost a
#      table is caught before a customer finds it.
#   3. pings the health check. A success means "a restore worked this week"; a
#      failure carries the step that broke.
#
# It cleans up the scratch database even when it fails, because a failed check
# that leaves a database behind becomes tomorrow's mystery.
#
set -euo pipefail

CONFIG=${NORTHSTAR_BACKUP_ENV:-/etc/northstar/backup.env}
if [ ! -r "$CONFIG" ]; then
    echo "no config at $CONFIG - run ops/box/install.sh first" >&2
    exit 1
fi
# shellcheck disable=SC1090
set -a; . "$CONFIG"; set +a

COMPOSE_FILE=${COMPOSE_FILE:-/opt/northstar/crm_backend/docker-compose.prod.yml}
SCRATCH=crm_restore_check
WORK=$(mktemp -d)

fail() {
    echo "RESTORE CHECK FAILED: $*" >&2
    if [ -n "${HEALTHCHECK_FAIL_URL:-}" ]; then
        curl -fsS -m 10 --retry 3 --data "$*" "$HEALTHCHECK_FAIL_URL" >/dev/null || true
    fi
    exit 1
}
cleanup() {
    compose exec -T db psql -U "$POSTGRES_USER" -d postgres \
        -c "DROP DATABASE IF EXISTS $SCRATCH" >/dev/null 2>&1 || true
    rm -rf "$WORK"
}
trap cleanup EXIT
trap 'fail "line $LINENO"' ERR

compose() { docker compose -f "$COMPOSE_FILE" "$@"; }

export RESTIC_REPOSITORY="${RESTIC_REPOSITORY:?RESTIC_REPOSITORY missing}"
export RESTIC_PASSWORD="${RESTIC_PASSWORD:?RESTIC_PASSWORD missing}"

echo "[$(date -u +%FT%TZ)] repository check"
restic check --read-data-subset=5% || fail "restic check"

echo "[$(date -u +%FT%TZ)] restore newest snapshot"
restic restore latest --target "$WORK" || fail "restic restore"
DUMP=$(find "$WORK" -name 'db-*.dump' -type f | sort | tail -1)
[ -n "$DUMP" ] || fail "the newest snapshot holds no database dump"
# The dump comes back owned by root inside the temp dir; the db container reads
# it from a mounted path rather than a pipe, so it needs to be readable.
chmod 0644 "$DUMP"
cp "$DUMP" /tmp/restore-check.dump

echo "[$(date -u +%FT%TZ)] restore into $SCRATCH"
compose exec -T db psql -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS $SCRATCH" >/dev/null
compose exec -T db psql -U "$POSTGRES_USER" -d postgres -c "CREATE DATABASE $SCRATCH" >/dev/null
compose cp /tmp/restore-check.dump db:/tmp/restore-check.dump
compose exec -T db pg_restore -U "$POSTGRES_USER" -d "$SCRATCH" --no-owner --exit-on-error /tmp/restore-check.dump \
    || fail "pg_restore into the scratch database"

echo "[$(date -u +%FT%TZ)] compare row counts"
for table in tenants users contacts invoices invoice_items audit_log messages; do
    live=$(compose exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select count(*) from $table" 2>/dev/null || echo missing)
    restored=$(compose exec -T db psql -U "$POSTGRES_USER" -d "$SCRATCH" -Atc "select count(*) from $table" 2>/dev/null || echo missing)
    if [ "$live" = "missing" ] || [ "$restored" = "missing" ]; then
        fail "$table does not exist on one side (live=$live restored=$restored)"
    fi
    # The live table keeps growing after the snapshot was taken, so the restored
    # count may be lower; it must never be zero when the live one is not, and it
    # must never be higher.
    if [ "$restored" -gt "$live" ]; then
        fail "$table has more rows restored ($restored) than live ($live)"
    fi
    if [ "$live" -gt 0 ] && [ "$restored" -eq 0 ]; then
        fail "$table restored empty while live has $live rows"
    fi
    echo "  $table live=$live restored=$restored"
done

if [ -z "${HEALTHCHECK_PING_URL:-}" ]; then
    echo "no HEALTHCHECK_PING_URL: the check ran but nothing would notice it stopping" >&2
    exit 2
fi
curl -fsS -m 10 --retry 3 "$HEALTHCHECK_PING_URL" >/dev/null || true
echo "[$(date -u +%FT%TZ)] done"
