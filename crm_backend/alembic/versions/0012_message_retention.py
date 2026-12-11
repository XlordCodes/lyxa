"""a workspace decides how long it keeps WhatsApp messages

Revision ID: 0012_message_retention
Revises: 0011_merge_conversations
Create Date: 2026-12-11

Messages were kept forever, with no setting and no job that deleted anything.
A tenant whose customer exercises erasure under India's DPDP Act had to find
every row by hand, and there was no way to say "keep six months" at all.

``message_retention_days`` is nullable and defaults to null, which means keep
forever. A workspace that has not decided should not lose history to a default
it never chose.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0012_message_retention"
down_revision: Union[str, Sequence[str], None] = "0011_merge_conversations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("message_retention_days", sa.Integer(), nullable=True))
    # Zero or a negative number of days would delete every message the moment it
    # arrived, which is never what someone means. Null is the way to say forever.
    op.create_check_constraint(
        "ck_tenants_message_retention_positive",
        "tenants",
        "message_retention_days IS NULL OR message_retention_days >= 1",
    )


def downgrade() -> None:
    op.drop_constraint("ck_tenants_message_retention_positive", "tenants", type_="check")
    op.drop_column("tenants", "message_retention_days")
