# tests/unit/test_the_workspace_date.py
"""
One definition of today.

The recurring path used to answer "today" twice: the create screen stored the
date the person picked, and the sweep compared against the UTC date. For the
first hours of every Indian day those are different days, so a retainer created
at 00:30 on the 1st was not due until the next night - a defect whichever zone
is right, because the two sides disagreed.

These tests pin the conversion, and then pin that the three callers keep asking
this one place, so the answers cannot drift apart again.
"""
from datetime import date, datetime, timezone
from pathlib import Path

from app.core import clock


def test_the_workspace_date_is_ahead_of_utc_in_the_first_hours_of_an_indian_day():
    """19:13 UTC on the 19th is 00:43 on the 20th in India."""
    assert clock.today(datetime(2026, 12, 19, 19, 13, tzinfo=timezone.utc)) == date(2026, 12, 20)


def test_the_workspace_date_is_the_utc_date_in_the_middle_of_the_indian_day():
    assert clock.today(datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc)) == date(2026, 12, 19)


def test_a_naive_instant_is_read_as_utc_rather_than_rejected():
    assert clock.today(datetime(2026, 12, 19, 19, 13)) == date(2026, 12, 20)


def test_the_recurring_path_asks_one_place_for_today():
    """No file in the recurring path may compute a date of its own.

    A second definition is how the sweep and the screen came to disagree, and a
    test that only checked the sweep would pass while the button drifted.
    """
    root = Path(__file__).resolve().parents[2]  # crm_backend/
    files = [
        root / "app/api/recurring.py",
        root / "app/services/recurring_invoices.py",
        root / "app/tasks/recurring_tasks.py",
    ]
    offenders = []
    for path in files:
        text = path.read_text()
        for pattern in ("date.today()", "datetime.now(timezone.utc).date()"):
            if pattern in text:
                offenders.append(f"{path.name}: {pattern}")
    assert not offenders, (
        "these answer today for themselves instead of asking app.core.clock: "
        + ", ".join(offenders)
    )
