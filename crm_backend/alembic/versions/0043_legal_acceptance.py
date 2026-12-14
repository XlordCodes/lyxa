"""what a person accepted when they signed up

Revision ID: 0043_legal_acceptance
Revises: 0042_invoice_history
Create Date: 2026-12-14

A dispute about which terms applied is answered from the system or not at all.
Nothing recorded that before this: registration was self-serve and the agreement
between the workspace owner and the product existed only in the browser that
clicked the button.

One row per document per acceptance, so "which version of the privacy notice"
is a query rather than a reconstruction. The table only appends, the same way
invoice_history does: an acceptance that can be edited is not a record.

The document text is not stored here. The row names a version, and the text for
that version is the deployment's business: this table is the receipt, not the
contract.
"""

from typing import Sequence, Union

from alembic import op

from app.core.rls import policy_statements

revision: str = "0043_legal_acceptance"
down_revision: Union[str, Sequence[str], None] = "0042_invoice_history"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE legal_acceptances (
            id BIGSERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            document VARCHAR(16) NOT NULL,
            version VARCHAR(64) NOT NULL,
            published BOOLEAN NOT NULL DEFAULT false,
            accepted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            ip_address VARCHAR(45),
            user_agent VARCHAR(255),
            CONSTRAINT ck_legal_document CHECK (document IN ('terms', 'privacy'))
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_legal_acceptances_user ON legal_acceptances "
        "(tenant_id, user_id, accepted_at DESC)"
    )
    for statement in policy_statements("legal_acceptances", "tenant_id"):
        op.execute(statement)
    op.execute(
        """
        CREATE FUNCTION legal_acceptances_is_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'legal_acceptances is append only: % refused', TG_OP;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER trg_legal_acceptances_append_only "
        "BEFORE UPDATE OR DELETE ON legal_acceptances "
        "FOR EACH ROW EXECUTE FUNCTION legal_acceptances_is_append_only()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_legal_acceptances_append_only ON legal_acceptances")
    op.execute("DROP FUNCTION IF EXISTS legal_acceptances_is_append_only()")
    op.execute("DROP TABLE IF EXISTS legal_acceptances")
