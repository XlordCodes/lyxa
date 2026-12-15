#!/bin/bash
#
# Five-minute check that the box is serving, from outside itself.
#
# Cron cannot tell you the site is down if cron runs on the site. So this asks
# the public readiness endpoint the same question a load balancer would, and
# reports the answer to a service that lives somewhere else. Two failures in a
# row is an alert; one is a blip.
#
set -euo pipefail

CONFIG=${NORTHSTAR_BACKUP_ENV:-/etc/northstar/backup.env}
# shellcheck disable=SC1090
set -a; . "$CONFIG"; set +a

URL=${PUBLIC_READY_URL:?PUBLIC_READY_URL missing}
BOX_PING_URL=${BOX_PING_URL:?BOX_PING_URL missing}

code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$URL" || echo 000)
if [ "$code" = "200" ]; then
    curl -fsS -m 10 --retry 2 "$BOX_PING_URL" >/dev/null || true
    exit 0
fi
# /ops/ready answers 503 when the database is unreachable, which is the state
# worth alerting on: the process is up, so a process check would say "fine".
curl -fsS -m 10 --retry 2 --data "ready returned $code" "${BOX_PING_URL}/fail" >/dev/null || true
echo "readiness returned $code" >&2
exit 1
