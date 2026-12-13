"""index the recent-activity feed by the column it is ordered by

Revision ID: 0031_activity_feed_index
Revises: 0030_notifications
Create Date: 2026-12-13

The dashboard reads activity_feed newest-first for one person on every load
(audit_repo.recent_for_user), and nothing indexed the column it sorts by. The
table has no tenant_id of its own - the row belongs to a user, and the user
belongs to a workspace - so the index is (user_id, created_at).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0031_activity_feed_index"
down_revision: Union[str, Sequence[str], None] = "0030_notifications"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_activity_feed_user_created",
        "activity_feed",
        ["user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_activity_feed_user_created", table_name="activity_feed")
