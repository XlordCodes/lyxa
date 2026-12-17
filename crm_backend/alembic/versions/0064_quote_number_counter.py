"""A quote number is issued once, from a counter

Numbering took the count of a workspace's quotes and added one. Delete a draft
and the next quote gets the number the deleted one had: two documents with one
number, one of them already in a customer's inbox.

The counter is a row per workspace per year, incremented atomically with the
insert. Existing workspaces start from the highest number they have written, so
no number is reissued across this migration either.

Revision ID: 0064_quote_number_counter
Revises: 0063_notif_dedupe_per_user
"""

import sqlalchemy as sa
from alembic import op

from app.core.rls import policy_statements

revision = "0064_quote_number_counter"
down_revision = "0063_notif_dedupe_per_user"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE quote_counters (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            year VARCHAR(2) NOT NULL,
            last_number INTEGER NOT NULL DEFAULT 0,
            CONSTRAINT uq_quote_counters_tenant_year UNIQUE (tenant_id, year)
        );
        """
    )
    # Every workspace starts from the highest number it has already written.
    op.execute(
        """
        INSERT INTO quote_counters (tenant_id, year, last_number)
        SELECT tenant_id,
               split_part(number, '/', 2),
               max(CAST(split_part(number, '/', 3) AS INTEGER))
        FROM quotes
        WHERE number IS NOT NULL
          AND number LIKE 'Q/%/%'
        GROUP BY tenant_id, split_part(number, '/', 2);
        """
    )
    op.execute(
        """
        ALTER TABLE quote_counters ENABLE ROW LEVEL SECURITY;
        ALTER TABLE quote_counters FORCE ROW LEVEL SECURITY;
        """
    )
    for statement in policy_statements("quote_counters", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS quote_counters;")
