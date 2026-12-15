# tests/integration/test_box_scripts.py
"""
The single-box deployment has to look after itself, and this is the part that
says so in the build.

Choosing a droplet over a managed platform moved four things onto the box:
backups, the restore check, security patching and a health check that runs from
somewhere else. Each is a shell script under ops/box plus a line of cron, and
none of them is exercised by the application suite - so what is tested here is
the part a test can honestly hold: that the scripts parse, that cron points at
scripts that exist, that the failure path actually reports, and that the
compose file gives the documents volume the mount the app demands.

The scripts themselves run against docker, restic and a real droplet. A test
that pretended to run them would be a test of a mock.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
BOX = BACKEND / "ops" / "box"
COMPOSE = BACKEND / "docker-compose.prod.yml"

SCRIPTS = ["backup.sh", "restore-check.sh", "healthcheck.sh", "install.sh"]


@pytest.mark.parametrize("name", SCRIPTS)
def test_the_script_parses(name: str) -> None:
    path = BOX / name
    assert path.exists(), f"{name} is missing from ops/box"
    result = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", ["backup.sh", "restore-check.sh", "healthcheck.sh"])
def test_it_stops_on_the_first_error(name: str) -> None:
    """`set -euo pipefail` or a failed dump is followed by a successful upload."""
    text = (BOX / name).read_text()
    assert "set -euo pipefail" in text


@pytest.mark.parametrize("name", ["backup.sh", "restore-check.sh"])
def test_a_failed_backup_is_reported_off_the_box(name: str) -> None:
    """
    The failure has to leave the machine.

    A backup that stops running is the normal way this goes wrong, and the only
    thing that notices is a ping that never arrives. So the script pings a
    failure URL with the step that broke, and it refuses to be quiet when no
    health check is configured at all - a backup nobody would notice missing is
    a backup you do not have.
    """
    text = (BOX / name).read_text()
    assert "HEALTHCHECK_FAIL_URL" in text
    assert "exit 2" in text, "no loud exit when the health check is unconfigured"


def test_the_health_check_reports_from_outside_the_box() -> None:
    """
    Cron cannot tell you the site is down if cron runs on the site.

    So the readiness check pings a service that lives somewhere else, and it
    refuses to run without that URL rather than succeeding quietly.
    """
    text = (BOX / "healthcheck.sh").read_text()
    assert "PUBLIC_READY_URL:?" in text
    assert "BOX_PING_URL:?" in text
    assert "/fail" in text
    assert "ops/ready" in text or "PUBLIC_READY_URL" in text


def test_cron_points_at_scripts_that_exist() -> None:
    text = (BOX / "cron.d-northstar").read_text()
    referenced = set(re.findall(r"__BOX_DIR__/([\w.-]+\.sh)", text))
    assert referenced == {"backup.sh", "restore-check.sh", "healthcheck.sh"}, referenced
    for name in referenced:
        assert (BOX / name).exists(), f"cron runs {name}, which does not exist"
    # The install script substitutes the real directory; an unsubstituted marker
    # in the installed file would be a cron line that runs nothing.
    assert "__BOX_DIR__" in text
    assert "__BOX_DIR__" in (BOX / "install.sh").read_text()


def test_the_backup_copies_both_the_database_and_the_documents() -> None:
    text = (BOX / "backup.sh").read_text()
    assert "pg_dump" in text
    assert "-C /data" in text, "the documents volume is not copied"
    assert "restic backup" in text, "nothing leaves the box"
    assert "--keep-daily" in text and "--keep-weekly" in text


def test_the_restore_check_compares_against_the_live_database() -> None:
    text = (BOX / "restore-check.sh").read_text()
    assert "restic restore latest" in text
    assert "pg_restore" in text
    assert "count(*)" in text
    assert "DROP DATABASE IF EXISTS" in text, "a failed check would leave a database behind"


def test_security_updates_are_unattended() -> None:
    text = (BOX / "install.sh").read_text()
    assert "unattended-upgrades" in text
    assert "20auto-upgrades" in text, "the mechanism is configured but never switched on"
    conf = (BOX / "51-northstar-unattended-upgrades").read_text()
    assert "security" in conf
    assert "Automatic-Reboot" in conf


def test_log_retention_is_capped_on_the_box() -> None:
    """
    On a managed platform the log window is the platform's; here it is ours.

    The app writes only to stdout, so journald is the whole log store, and a
    retention promise in the privacy notice that nothing enforces is a promise
    the first noisy day breaks.
    """
    text = (BOX / "install.sh").read_text()
    assert "journald.conf.d" in text
    assert "MaxRetentionSec" in text
    assert "SystemMaxUse" in text


def test_the_compose_file_gives_documents_a_volume() -> None:
    """
    The app refuses to start when its storage path is not a mount.

    Without this, the single-box deployment comes up once and then refuses after
    the first deploy - and the obvious fix at that moment is to set
    FILE_STORAGE_ALLOW_UNMOUNTED, which is how customer files get lost quietly.
    """
    text = COMPOSE.read_text()
    assert "FILE_STORAGE_DIR=/data" in text
    assert "documents:/data" in text
    assert re.search(r"^  documents:$", text, re.M), "the volume is mounted but not declared"
    # A fresh named volume is owned by root and the image runs as appuser, so
    # the container has to start as root for entrypoint.sh to chown it.
    assert 'user: "0:0"' in text
