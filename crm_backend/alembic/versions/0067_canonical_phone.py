"""one number, one spelling: canonicalise the numbers already stored

Revision ID: 0067_canonical_phone
Revises: 0066_invoice_outlives_customer
Create Date: 2026-12-18

The door stores one canonical spelling of every phone number now: a contact, a
lead, a message sent through the API and a conversation all resolve the number
through ``app.core.phones.canonical_phone`` before it is written. What this
migration does is repair the rows that were written before it, so that the one
number is one row rather than several spellings of it.

The tables, and why each one matters:

- ``contacts`` - the record an erasure, a consent check and an invoice send look
  up. Two spellings here are two customers, and only one of them is found.
- ``leads`` - matched against inbound activity by number.
- ``conversations`` and ``chat_messages`` - one thread per person, or the inbox
  shows the same customer twice with half the history each.
- ``messages`` (the legacy SMS table) and ``bulk_messages`` - the record of what
  was sent to whom.

**It refuses rather than merging.** Two contacts for one number are two records
with two histories, possibly two owners and two sets of deals hanging off them.
Which one survives is the workspace's decision, not a migration's, so this stops
before writing anything and reports the count, the workspaces and the row ids.
Run it again once those are resolved and the repair lands.

A value that is not a resolvable mobile number - a landline, a fragment, an
email address typed into the phone column - is left exactly as it is. Guessing
at it would destroy the only record of what somebody typed.

``downgrade`` does nothing on purpose: the previous spellings are not recorded
anywhere, so there is nothing to put back. Say so rather than pretending.
"""

from collections import defaultdict
import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0067_canonical_phone"
down_revision: Union[str, Sequence[str], None] = "0066_invoice_outlives_customer"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BYPASS = "bypass"

# --- A frozen copy of the canonicalisation -----------------------------------
#
# Copied from app/core/phones.py rather than imported: a migration has to keep
# doing what it did on the day it ran, and importing the application's current
# function would make a later change to it rewrite history. If the rule changes,
# the change belongs in a new migration.


_DIGITS = re.compile(r"\D")
DEFAULT_COUNTRY_CODE = "91"
_MOBILE_FIRST_DIGITS = "6789"


def _canonical(value):
    """The canonical number, or None when this cannot be resolved to one."""
    if value is None:
        return None
    raw = str(value).strip()
    digits = _DIGITS.sub("", raw)
    if not digits:
        return None

    had_plus = raw.startswith("+")
    if digits.startswith("00"):
        digits = digits[2:]
        had_plus = True

    if had_plus:
        national = digits
        if national.startswith(DEFAULT_COUNTRY_CODE) and len(national) > 10:
            national = national[len(DEFAULT_COUNTRY_CODE):]
            if len(national) == 10 and national[0] not in _MOBILE_FIRST_DIGITS:
                return None
            return f"+{DEFAULT_COUNTRY_CODE}{national}"
        if len(national) == 10:
            if national[0] not in _MOBILE_FIRST_DIGITS:
                return None
            return f"+{DEFAULT_COUNTRY_CODE}{national}"
        return f"+{national}"

    while digits.startswith("0"):
        digits = digits[1:]

    if len(digits) == 10:
        if digits[0] not in _MOBILE_FIRST_DIGITS:
            return None
        return f"+{DEFAULT_COUNTRY_CODE}{digits}"

    if digits.startswith(DEFAULT_COUNTRY_CODE) and len(digits) > 10:
        return f"+{digits}"

    return None


def _duplicates(bind) -> dict:
    """Contacts that would share one number once canonicalised, by workspace."""
    rows = bind.execute(
        sa.text("SELECT id, tenant_id, phone FROM contacts WHERE phone IS NOT NULL")
    ).fetchall()

    grouped = defaultdict(list)
    for contact_id, tenant_id, phone in rows:
        canonical = _canonical(phone)
        if canonical:
            grouped[(tenant_id, canonical)].append(contact_id)

    return {key: ids for key, ids in grouped.items() if len(ids) > 1}


def _rewrite(bind, table: str, column: str) -> tuple[int, int]:
    """
    Canonicalise one column in place.

    Returns (changed, left alone). A row whose value cannot be resolved is left
    alone: it is the only record of what somebody typed.
    """
    rows = bind.execute(
        sa.text(f"SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL")
    ).fetchall()

    changed = []
    left = 0
    for row_id, value in rows:
        canonical = _canonical(value)
        if canonical is None:
            left += 1
        elif canonical != value:
            changed.append({"id": row_id, "value": canonical})

    if changed:
        bind.execute(
            sa.text(f"UPDATE {table} SET {column} = :value WHERE id = :id"),
            changed,
        )
    return len(changed), left


def upgrade() -> None:
    bind = op.get_bind()

    # Every tenant-scoped table here is FORCE ROW LEVEL SECURITY, so a migration
    # that repairs across tenants has to say so.
    op.execute(f"SET LOCAL app.current_tenant = '{BYPASS}'")

    duplicates = _duplicates(bind)
    if duplicates:
        detail = "; ".join(
            f"workspace {tenant} holds {len(ids)} contacts for {number} (ids {sorted(ids)})"
            for (tenant, number), ids in sorted(duplicates.items())
        )
        raise RuntimeError(
            f"{sum(len(ids) for ids in duplicates.values())} contacts in "
            f"{len(duplicates)} group(s) would share one number once canonicalised: "
            f"{detail}. Nothing was changed. Two records for one customer are a "
            "decision for the workspace - merge them there, then run this migration "
            "again."
        )

    targets = (
        ("contacts", "phone"),
        ("leads", "phone"),
        ("conversations", "customer_number"),
        ("chat_messages", "from_number"),
        ("messages", "from_number"),
        ("messages", "to_number"),
        ("bulk_messages", "to_number"),
    )

    report = []
    for table, column in targets:
        changed, left = _rewrite(bind, table, column)
        report.append(f"{table}.{column}: {changed} rewritten, {left} left as typed")

    # The count is the answer to "what did this migration do", so it is written
    # where a deploy log keeps it rather than only in the row counts.
    print("0067_canonical_phone: " + "; ".join(report))


def downgrade() -> None:
    # Nothing to undo: the previous spellings were not recorded, and inventing
    # them back would be a guess written into somebody's customer records.
    pass
