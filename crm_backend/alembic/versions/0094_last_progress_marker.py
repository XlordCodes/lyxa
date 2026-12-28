"""a campaign says when it last moved

A campaign that dies mid-send looks exactly like one that is working: the status
says "running" and nothing else changes. The reaper stops campaigns that were
queued and never started, and it deliberately leaves "running" alone, because a
reaper that guesses about a live send turns one stuck campaign into a half-sent
one. That leaves the worker that died after the status moved, which is a row that
looks live for ever.

This column is what makes the difference visible: the worker writes it as it
works, so a row whose marker is old is a row nothing is working on. Nullable,
because every campaign that already exists has no marker to backfill and a guess
would be worse than the absence - the reaper reads queued_at as the fallback, which
is when the campaign entered the queue and therefore the last moment anything is
known to have happened.

Revision ID: 0094_last_progress_marker
Revises: 0093_a_record_carries_files
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0094_last_progress_marker"
down_revision: Union[str, None] = "0093_a_record_carries_files"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "bulk_jobs",
        sa.Column("last_progress_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("bulk_jobs", "last_progress_at")
