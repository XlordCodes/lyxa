"""a token can be told to stop working

Revision ID: 0027_token_version
Revises: 0026_invoice_document
Create Date: 2026-12-13

A token is valid until it expires, and nothing else could end it: removing a
teammate, demoting them or changing their password left the token they already
held working for up to thirty minutes. This column is the version the token was
minted against. Bumping it on a role change, a password change or a removal
makes every token minted before that moment stale, and the check is one integer
comparison on a row the request already loads.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0027_token_version"
down_revision: Union[str, Sequence[str], None] = "0026_invoice_document"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("users", "token_version")
