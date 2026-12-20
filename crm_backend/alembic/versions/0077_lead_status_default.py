"""A lead's status is never NULL

The column had a Python default and no database default, so any insert that did
not name it wrote a NULL - and the list endpoint types status as an enum, so one
such row made GET /leads answer a response-validation error for the whole
workspace. 205 seeded rows in the demo workspace were exactly that.

Every insert path in the app names "new" today (the repo, the import and the web
form), so this is not fixing a live path: it is closing the hole that a fourth
path, a seeder or a raw statement would fall through. The backfill makes the
existing rows readable again.

Revision ID: 0077_lead_status_default
Revises: 0076_saved_views
"""

import sqlalchemy as sa
from alembic import op

revision = "0077_lead_status_default"
down_revision = "0076_saved_views"


def upgrade() -> None:
    op.execute("UPDATE leads SET status = 'new' WHERE status IS NULL")
    op.alter_column(
        "leads",
        "status",
        existing_type=sa.String(),
        nullable=False,
        server_default="new",
    )


def downgrade() -> None:
    op.alter_column("leads", "status", existing_type=sa.String(), server_default=None)
