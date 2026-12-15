#!/bin/bash
#
# Turn a fresh DigitalOcean droplet into a box that looks after itself.
#
# Paste-and-run on a new Ubuntu 22.04 or 24.04 droplet, as root, after the
# repository is at /opt/northstar and the stack has come up once:
#
#   sudo /opt/northstar/crm_backend/ops/box/install.sh
#
# It installs the four things that made a managed platform the easier choice,
# so that choosing the cheaper box does not mean choosing to spend evenings on
# it:
#
#   * restic, and a nightly backup that leaves the box (ops/box/backup.sh)
#   * a weekly restore check that fails loudly (ops/box/restore-check.sh)
#   * unattended security upgrades, and a reboot window when the kernel needs it
#   * a five-minute health check that pings a service off the box, so a dead
#     site is noticed by something other than the person who cannot open it
#
# It writes /etc/northstar/backup.env with empty values and refuses to install
# the cron jobs until they are filled in, because a backup with no destination
# is the failure this whole file exists to prevent. Nothing here spends money.
#
set -euo pipefail

REPO=${REPO:-/opt/northstar}
COMPOSE_FILE=${COMPOSE_FILE:-$REPO/crm_backend/docker-compose.prod.yml}
ENV_FILE=/etc/northstar/backup.env
CRON_FILE=/etc/cron.d/northstar
BOX_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

say() { printf '\n== %s\n' "$*"; }

if [ "$(id -u)" != "0" ]; then
    echo "run this as root (sudo $0)" >&2
    exit 1
fi

say "packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq restic curl unattended-upgrades ca-certificates

say "unattended security upgrades"
install -m 0644 "$BOX_DIR/51-northstar-unattended-upgrades" \
    /etc/apt/apt.conf.d/51-northstar-unattended-upgrades
# 20auto-upgrades is the switch that turns the whole mechanism on; without it
# the config above is inert and the box quietly stops patching.
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
EOF
systemctl enable --now unattended-upgrades >/dev/null 2>&1 || true

say "log retention"
# The application writes one JSON line per event to stdout and nothing to disk,
# so the only log store on this box is journald. Capping it here is what makes
# the retention promise in the privacy notice true rather than aspirational.
install -d -m 0755 /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/60-northstar.conf <<'JOURNALD'
[Journal]
# Fourteen days and half a gigabyte: enough to investigate something that
# happened last week, small enough that a noisy day cannot fill the disk.
SystemMaxUse=500M
MaxRetentionSec=14day
JOURNALD
systemctl restart systemd-journald >/dev/null 2>&1 || true

say "configuration"
install -d -m 0750 /etc/northstar /var/backups/northstar /var/log/northstar
if [ ! -f "$ENV_FILE" ]; then
    cat > "$ENV_FILE" <<EOF
# Fill these in, then run install.sh again. chmod 600, root only.
COMPOSE_FILE=$COMPOSE_FILE
POSTGRES_USER=
POSTGRES_DB=
# restic repository: an S3-compatible bucket, for example
# RESTIC_REPOSITORY=s3:https://<account>.r2.cloudflarestorage.com/<bucket>/northstar
RESTIC_REPOSITORY=
RESTIC_PASSWORD=
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
# Create two free checks at healthchecks.io: one for the nightly backup, one for
# the box itself, and paste their ping URLs here.
HEALTHCHECK_PING_URL=
HEALTHCHECK_FAIL_URL=
BOX_PING_URL=
BACKUP_DIR=/var/backups/northstar
PUBLIC_READY_URL=https://api.example.com/ops/ready
EOF
    chmod 600 "$ENV_FILE"
    echo "wrote $ENV_FILE - fill it in and run this again"
    exit 0
fi

missing=""
for key in POSTGRES_USER POSTGRES_DB RESTIC_REPOSITORY RESTIC_PASSWORD \
           AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY HEALTHCHECK_PING_URL \
           HEALTHCHECK_FAIL_URL BOX_PING_URL PUBLIC_READY_URL; do
    value=$(grep -E "^$key=" "$ENV_FILE" | cut -d= -f2- || true)
    if [ -z "$value" ]; then missing="$missing $key"; fi
done
if [ -n "$missing" ]; then
    echo "these are still empty in $ENV_FILE:$missing" >&2
    echo "the cron jobs are not installed until they are filled in: a backup with no destination is not a backup" >&2
    exit 1
fi

say "cron"
install -m 0644 "$BOX_DIR/cron.d-northstar" "$CRON_FILE"
# The cron file refers to the scripts where they live in the repository, so a
# fix to a script is live without reinstalling anything.
sed -i "s#__BOX_DIR__#$BOX_DIR#g" "$CRON_FILE"

say "first run"
"$BOX_DIR/backup.sh" || { echo "the first backup failed; cron is installed but will keep failing" >&2; exit 1; }
"$BOX_DIR/healthcheck.sh" || echo "the readiness ping failed once; it will retry every five minutes"

say "done"
cat <<EOF
Installed:
  nightly backup   02:15 UTC  -> $BOX_DIR/backup.sh
  weekly restore   03:45 UTC Sundays -> $BOX_DIR/restore-check.sh
  health check     every 5 minutes -> $BOX_DIR/healthcheck.sh
  security patches daily, unattended; reboot at 04:30 when required
Logs: /var/log/northstar/backup.log
The two healthchecks.io checks should be green now. If the nightly one goes
red, the alert carries the step that failed.
EOF
