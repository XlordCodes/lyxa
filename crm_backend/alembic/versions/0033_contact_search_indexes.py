"""trigram indexes so contact search does not read the whole workspace

Revision ID: 0033_contact_search_indexes
Revises: 0032_export_jobs
Create Date: 2026-12-13

The contact search box matches a substring across name, email, phone and the
company inside custom_fields. A btree index cannot answer "contains", so every
keystroke read every contact in the workspace: 50,000 contacts measured at 89 ms
locally, and it grows with the workspace.

pg_trgm indexes the three-letter fragments instead, so the same query reads an
index. The same 50,000 contacts, measured the same way: 0.14 ms.

The company index is an expression index because the value lives inside the JSON
column, and it is not optional: with the other three in place but not that one,
the planner gives up on the whole OR and falls back to the sequential scan.

A note for anyone reading a plan later: a trigram index helps from three
characters up. A one or two character search still scans, which is the right
trade for not indexing every two-letter fragment in the workspace.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0033_contact_search_indexes"
down_revision: Union[str, Sequence[str], None] = "0032_export_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Available in every supported Postgres build (it is contrib, shipped with
    # the server packages and enabled on the managed providers we target).
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.execute(
        "CREATE INDEX ix_contacts_name_trgm ON contacts "
        "USING gin (name gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_contacts_email_trgm ON contacts "
        "USING gin (email gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_contacts_phone_trgm ON contacts "
        "USING gin (phone gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_contacts_company_trgm ON contacts "
        "USING gin ((custom_fields->>'company') gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_contacts_company_trgm")
    op.execute("DROP INDEX IF EXISTS ix_contacts_phone_trgm")
    op.execute("DROP INDEX IF EXISTS ix_contacts_email_trgm")
    op.execute("DROP INDEX IF EXISTS ix_contacts_name_trgm")
    # The extension is left in place: other things may use it, and dropping it
    # would take their indexes with it.
