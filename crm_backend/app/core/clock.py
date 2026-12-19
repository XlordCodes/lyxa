# app/core/clock.py
"""
What "today" means.

A workspace's date is not the UTC date. A retainer created at 00:30 in India on
the 1st is due on the 1st: to the person reading the screen the 1st started half
an hour ago, and a sweep that answers "it is still the 30th" bills them a night
late and says nothing about why.

The create path stores the date the person picked; the sweep, the "run it now"
button and the is-due flag all compare against this. They disagreed before this
module existed - one side used the local date and the other the UTC date - which
is a defect whichever zone is right, because for the first hours of every Indian
day the two sides are on different days.
"""

from datetime import date, datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

#: The zone a workspace's day is measured in. Every workspace today is in India,
#: so this is the country's zone rather than UTC. A per-workspace timezone column
#: is the thing to add when the product sells outside India, and until then this
#: is the one place to change.
WORKSPACE_TIMEZONE = ZoneInfo("Asia/Kolkata")


def today(now: Optional[datetime] = None) -> date:
    """The workspace's date, not the server's.

    ``now`` exists so a test can stand at a chosen instant rather than waiting
    for one; callers pass nothing.
    """
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(WORKSPACE_TIMEZONE).date()
