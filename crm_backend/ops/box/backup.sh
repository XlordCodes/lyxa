#!/bin/bash
#
# The nightly backup for the single-box deployment.
#
# Run from cron on the box (ops/box/install.sh writes the crontab). It does
# four things and refuses to pretend about any of them:
#
#   1. Dumps the database with pg_dump in custom format, from inside the db
#      container, so the client version always matches the server.
#   2. Copies the documents volume out through the app container, because the
#      database and the files are two separate things: restoring one does not
#      restore the other, and a database pointing at files that are not there
#      looks fine until a customer opens one.
#   3. Sends both to an object-storage bucket with restic, which encrypts them
#      and keeps a retention policy, so the copy leaves the box. A backup that
#      only exists on the machine it protects is not a backup.
#   4. Pings a health check on the way out, success or failure. This is the part
#      that makes the whole thing worth having: a backup that silently stopped
#      running three weeks ago is the normal way this fails, and the ping is the
#      only thing that notices.
#
# It exits non-zero on any failure, and it exits 2 when no health check is
# configured at all, because a backup nobody would notice missing is a backup
# you do not have.
#
# Configuration lives in /etc/northstar/backup.env (0600, written by install.sh):
#
#   COMPOSE_FILE=/opt/northstar/crm_backend/docker-compose.prod.yml
#   POSTGRES_USER=...  POSTGRES_DB=...
#   RESTIC_REPOSITORY=s3:https://<endpoint>/<bucket>/northstar
#   RESTIC_PASSWORD=...
#   AWS_ACCESS_KEY_ID=...  AWS_SECRET_ACCESS_KEY=...
#   HEALTHCHECK_PING_URL=https://hc-ping.com/<uuid>
#   HEALTHCHECK_FAIL_URL=https://hc-ping.com/<uuid>/fail
#   BACKUP_DIR=/var/backups/northstar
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
BACKUP_DIR=${BACKUP_DIR:-/var/backups/northstar}
STAMP=$(date -u +%Y-%m-%d)
mkdir -p "$BACKUP_DIR"

ping_ok() {
    if [ -n "${HEALTHCHECK_PING_URL:-}" ]; then
        curl -fsS -m 10 --retry 3 "$HEALTHCHECK_PING_URL" >/dev/null || true
    fi
}

# The failure path is the point of the whole script: it says what broke on the
# way out, so the alert that arrives names the step rather than "backup failed".
fail() {
    echo "BACKUP FAILED: $*" >&2
    if [ -n "${HEALTHCHECK_FAIL_URL:-}" ]; then
        curl -fsS -m 10 --retry 3 --data "$*" "$HEALTHCHECK_FAIL_URL" >/dev/null || true
    fi
    exit 1
}
trap 'fail "line $LINENO"' ERR

compose() { docker compose -f "$COMPOSE_FILE" "$@"; }

echo "[$(date -u +%FT%TZ)] dump"
DB_DUMP="$BACKUP_DIR/db-$STAMP.dump"
compose exec -T db pg_dump -U "${POSTGRES_USER:?POSTGRES_USER missing}" \
    -d "${POSTGRES_DB:?POSTGRES_DB missing}" --format=custom \
    > "$DB_DUMP" || fail "pg_dump"
# A dump that is a few bytes is a failed dump with a file around it.
SIZE=$(stat -c %s "$DB_DUMP")
if [ "$SIZE" -lt 4096 ]; then
    fail "dump is $SIZE bytes, which is not a database"
fi

echo "[$(date -u +%FT%TZ)] documents"
DOCS_TAR="$BACKUP_DIR/docs-$STAMP.tar.gz"
compose exec -T app tar -czf - -C /data . > "$DOCS_TAR" || fail "documents archive"

echo "[$(date -u +%FT%TZ)] offsite"
export RESTIC_REPOSITORY="${RESTIC_REPOSITORY:?RESTIC_REPOSITORY missing}"
export RESTIC_PASSWORD="${RESTIC_PASSWORD:?RESTIC_PASSWORD missing}"
restic snapshots >/dev/null 2>&1 || restic init || fail "restic init"
restic backup --tag "northstar-$STAMP" "$DB_DUMP" "$DOCS_TAR" || fail "restic backup"
# Keep a week of dailies and four weeklies. This is the retention the runbook
# promises; changing it here changes what a restore can reach.
restic forget --keep-daily 7 --keep-weekly 4 --prune || fail "restic forget"

# The local copies are only a staging area for the upload.
rm -f "$DB_DUMP" "$DOCS_TAR"

if [ -z "${HEALTHCHECK_PING_URL:-}" ]; then
    echo "no HEALTHCHECK_PING_URL: the backup ran but nothing would notice it stopping" >&2
    exit 2
fi
ping_ok
echo "[$(date -u +%FT%TZ)] done"
