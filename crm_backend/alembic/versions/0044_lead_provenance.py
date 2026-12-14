"""what a row imported from a spreadsheet can say about itself

Revision ID: 0044_lead_provenance
Revises: 0043_legal_acceptance
Create Date: 2026-12-15

A CSV import turns somebody else's list into rows this product will message. The
consent record already says whether a contact agreed; what it cannot say is where
that contact came from, which file and line, who imported it and on what basis.
Without that, a dispute about a message has no answer beyond "somebody uploaded a
file once".

One row per imported lead, written in the same transaction as the lead. It only
appends: provenance that can be edited is not provenance. `consent_basis` has no
"unknown" value on purpose - the import is refused instead, because a list whose
origin nobody can name is the list that gets a workspace's number restricted.
"""

from typing import Sequence, Union

from alembic import op

from app.core.rls import policy_statements

revision: str = "0044_lead_provenance"
down_revision: Union[str, Sequence[str], None] = "0043_legal_acceptance"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE lead_provenance (
            id BIGSERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
            source VARCHAR(32) NOT NULL,
            source_file VARCHAR(255),
            source_line INTEGER,
            consent_basis VARCHAR(32) NOT NULL,
            imported_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_lead_provenance_source
                CHECK (source IN ('csv_import', 'manual', 'api')),
            CONSTRAINT ck_lead_provenance_basis
                CHECK (consent_basis IN ('customer_provided', 'existing_relationship', 'shared_list'))
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_lead_provenance_lead ON lead_provenance (tenant_id, lead_id)"
    )
    op.execute(
        "CREATE INDEX ix_lead_provenance_recent ON lead_provenance (tenant_id, imported_at DESC)"
    )
    for statement in policy_statements("lead_provenance", "tenant_id"):
        op.execute(statement)
    op.execute(
        """
        CREATE FUNCTION lead_provenance_is_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'lead_provenance is append only: % refused', TG_OP;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER trg_lead_provenance_append_only "
        "BEFORE UPDATE OR DELETE ON lead_provenance "
        "FOR EACH ROW EXECUTE FUNCTION lead_provenance_is_append_only()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lead_provenance_append_only ON lead_provenance")
    op.execute("DROP FUNCTION IF EXISTS lead_provenance_is_append_only()")
    op.execute("DROP TABLE IF EXISTS lead_provenance")
