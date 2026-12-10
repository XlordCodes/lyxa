"""a payment reference is recorded once per workspace

Revision ID: 0004_payment_reference
Revises: 0003_roles_backfill
Create Date: 2026-12-11

Recording a payment twice with the same provider reference counted the money
twice: two payment rows, two ledger credits, and an invoice that could look
overpaid. The provider's reference id is the key that makes a retry a no-op, so
it gets a unique index scoped to the workspace, over the rows that have one.

If this revision finds duplicates it stops and names them. Two payments sharing
a reference are the same money recorded twice, and a migration is not the place
to decide which row to keep and which ledger credit to reverse - that needs
someone to look at the books.
"""

from alembic import op
import sqlalchemy as sa

revision = "0004_payment_reference"
down_revision = "0003_roles_backfill"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    duplicates = connection.execute(
        sa.text(
            """
            SELECT tenant_id, reference_id, count(*) AS copies,
                   array_agg(id ORDER BY id) AS payment_ids
            FROM payments
            WHERE reference_id IS NOT NULL
            GROUP BY tenant_id, reference_id
            HAVING count(*) > 1
            ORDER BY tenant_id, reference_id
            """
        )
    ).fetchall()

    if duplicates:
        detail = "\n".join(
            f"  workspace {row.tenant_id}, reference {row.reference_id!r}: payments {list(row.payment_ids)}"
            for row in duplicates
        )
        raise RuntimeError(
            "Duplicate payment references exist, so the unique index cannot be "
            "created. Two payments with one reference are the same payment "
            "recorded twice; decide which row and ledger entry to keep, then "
            "re-run this migration:\n" + detail
        )

    op.create_index(
        "uq_payment_tenant_reference",
        "payments",
        ["tenant_id", "reference_id"],
        unique=True,
        postgresql_where=sa.text("reference_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_payment_tenant_reference", table_name="payments")
