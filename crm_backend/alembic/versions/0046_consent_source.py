"""consent: where the yes came from

Revision ID: 0046_consent_source
Revises: 0045_tasks
Create Date: 2026-12-15

A marketing grant used to require the sentence the customer was shown, typed out
by whoever recorded it. In practice that was a paragraph nobody wrote, so the yes
either went unrecorded or got recorded with something meaningless in it.

The evidence that actually holds up is where it came from and when: "told us in
the shop, 14 December". So a source is now the thing a grant must carry, and the
sentence is kept only on rows that already have one.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0046_consent_source"
down_revision: Union[str, Sequence[str], None] = "0045_tasks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE consent_events ADD COLUMN source VARCHAR(32);

        ALTER TABLE consent_events
            ADD CONSTRAINT ck_consent_events_source
            CHECK (
                source IS NULL
                OR source IN ('inbound', 'website', 'in_person', 'import', 'other')
            );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE consent_events DROP CONSTRAINT IF EXISTS ck_consent_events_source;
        ALTER TABLE consent_events DROP COLUMN IF EXISTS source;
        """
    )
