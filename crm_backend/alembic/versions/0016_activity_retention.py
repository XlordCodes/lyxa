"""a workspace decides how long it keeps captured activity

Revision ID: 0016_activity_retention
Revises: 0015_restore_suggestion_cascade
Create Date: 2026-12-11

Retention covered WhatsApp messages only. Everything captured from email,
calendar feeds and pasted notes was kept forever with no window and no way to
set one, which is the same gap the message window closed, one table over.

``activity_retention_days`` is nullable and defaults to null, which means keep
forever: a workspace that has not decided should not lose history to a default
it never chose. The nightly prune measures it from ``occurred_at``, the date the
thing happened, not from when it was captured - an email from two years ago
forwarded today is two years old.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0016_activity_retention"
down_revision: Union[str, Sequence[str], None] = "0015_restore_suggestion_cascade"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("activity_retention_days", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_tenants_activity_retention_positive",
        "tenants",
        "activity_retention_days IS NULL OR activity_retention_days >= 1",
    )


def downgrade() -> None:
    op.drop_constraint("ck_tenants_activity_retention_positive", "tenants", type_="check")
    op.drop_column("tenants", "activity_retention_days")
