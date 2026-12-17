# tests/unit/test_no_fixed_value_lands_in_a_unique_column.py
"""
A test that commits for real cannot use a fixed value in a unique column.

Every test in the suite used to share one transaction and roll back, so a test
could post the same email address, phone number or provider message id as the
last one and never notice. The moment a file moves to the app-role fixture its
rows commit, and the second run of the same test collides on the index - or, if
the test reads the row back with ``.one()``, it finds two.

Two conversions found this the hard way: a fixed provider message id, and a fixed
contact address read back with ``.one()``. This is the sweep, so it does not have
to be found a third time.

It only checks the files that really commit - the ones in
``tests/integration/app_role_coverage.CONVERTED`` - because the rest still roll
back and the guard would be reporting a problem they do not have yet. As each
file converts, this check starts covering it.
"""

import re
from pathlib import Path

from tests.integration import app_role_coverage

HERE = Path(__file__).resolve().parent
INTEGRATION = HERE.parent / "integration"

#: Columns whose unique index spans the whole table, and how a test writes them.
#:
#: Tenant-scoped uniques are deliberately absent: invoices (tenant, financial
#: year, number), products (tenant, sku), companies (tenant, domain) and payments
#: (tenant, reference) are unique *within a workspace*, so a test that makes its
#: own workspace can use the same number every run and be right. Listing them
#: here would flag correct tests and teach the next person to ignore the guard.
#: contacts.phone has no unique index at all.
UNIQUE_COLUMNS = {
    "email": re.compile(r"""["']?email["']?\s*[:=]\s*f?["']([^"']+)["']"""),
    "message_id": re.compile(r"""["']?message_id["']?\s*[:=]\s*f?["']([^"']+)["']"""),
    "stored_name": re.compile(r"""["']?stored_name["']?\s*[:=]\s*f?["']([^"']+)["']"""),
    "token_hash": re.compile(r"""["']?token_hash["']?\s*[:=]\s*f?["']([^"']+)["']"""),
    "jti": re.compile(r"""["']?jti["']?\s*[:=]\s*f?["']([^"']+)["']"""),
}


def _fixed_values(path: Path) -> list[str]:
    """Literals in this file that would land in a unique column unchanged."""
    found = []
    text = path.read_text(errors="ignore")
    for line_number, line in enumerate(text.splitlines(), start=1):
        for column, pattern in UNIQUE_COLUMNS.items():
            for match in pattern.finditer(line):
                value = match.group(match.lastindex)
                if not value:
                    continue
                # A generated value is fine: it carries uuid4 or an f-string
                # expression that does.
                if "uuid" in value or "{" in value or "uuid" in line:
                    continue
                found.append(f"{path.name}:{line_number} {column}={value!r}")
    return found


def test_a_converted_file_has_no_fixed_value_in_a_unique_column():
    offenders = []
    for name in sorted(app_role_coverage.CONVERTED):
        path = INTEGRATION / name
        if path.exists():
            offenders.extend(_fixed_values(path))

    assert not offenders, (
        "these files commit for real, so a fixed value in a unique column "
        "collides on the next run or makes a .one() read find two rows: "
        + "; ".join(offenders)
    )


def test_the_sweep_still_covers_the_files_it_was_written_for():
    """A guard over an empty list is a guard that reports success for nothing."""
    converted = [name for name in app_role_coverage.CONVERTED if (INTEGRATION / name).exists()]
    assert len(converted) >= 5, (
        "the converted list has shrunk to "
        f"{converted}, so this sweep is barely checking anything"
    )
