"""A deleted message id stays deleted

Deleting a message removed the row, and the row was the only record that the
provider's message id had been handled. A redelivery of that id - and the
provider redelivers anything it did not get a 200 for - then stored the message
again, and for a message with a file it fetched and kept a second copy.

This table is the memory that outlives the row. It is written by the delete route,
by an erasure and by the retention sweep: every door a message leaves through
makes the same promise, so every door writes the same record.

Revision ID: 0069_message_tombstones
Revises: 0068_inbound_media
"""

import sqlalchemy as sa
from alembic import op

from app.core.rls import policy_statements

revision = "0069_message_tombstones"
down_revision = "0068_inbound_media"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE message_tombstones (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            wamid VARCHAR(200) NOT NULL,
            message_type VARCHAR(16),
            deleted_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            deleted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            CONSTRAINT uq_message_tombstones_tenant_wamid UNIQUE (tenant_id, wamid)
        );
        """
    )
    op.execute("CREATE INDEX ix_message_tombstones_tenant_id ON message_tombstones (tenant_id);")
    for statement in policy_statements("message_tombstones", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS message_tombstones;")
