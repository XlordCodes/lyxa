"""the invoice record points at the document that was issued elsewhere

Revision ID: 0026_invoice_document
Revises: 0025_stored_files
Create Date: 2026-12-12

Northstar does not issue GST invoices: the workspace's accounting tool does, and
this product carries the result. So the record holds what the document says -
who issued it, its number, its date - and the file itself.

There is deliberately no number of our own and no sequence: a number this
product invented would be the one number on the record that means nothing to a
tax officer.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0026_invoice_document"
down_revision: Union[str, Sequence[str], None] = "0025_stored_files"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("document_file_id", sa.Integer(), nullable=True))
    op.add_column("invoices", sa.Column("document_issuer", sa.String(length=120), nullable=True))
    op.add_column("invoices", sa.Column("document_number", sa.String(length=64), nullable=True))
    op.add_column("invoices", sa.Column("document_date", sa.Date(), nullable=True))
    op.create_foreign_key(
        "fk_invoices_document_file_id",
        "invoices",
        "stored_files",
        ["document_file_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_invoices_document_file_id", "invoices", type_="foreignkey")
    op.drop_column("invoices", "document_date")
    op.drop_column("invoices", "document_number")
    op.drop_column("invoices", "document_issuer")
    op.drop_column("invoices", "document_file_id")
