"""A file a customer sent has somewhere to live

A photo, a voice note, a document or a video arrives with a message and the
webhook logged "handler not yet implemented" and dropped it. Meta's media id
stops working after seven days and its download URL after five minutes, so what
is not fetched on arrival is gone - the message stayed and the file never
existed.

One row per file: the message it came with, the provider's ids, the type and
size, where the bytes are, and which of four things is true of it - pending,
stored, too large or failed. The unique key is (workspace, wamid) because the
provider redelivers a message it did not get a 200 for, and a redelivery must not
produce a second row or a second copy of the file.

Revision ID: 0068_inbound_media
Revises: 0067_canonical_phone
"""

import sqlalchemy as sa
from alembic import op

from app.core.rls import policy_statements

revision = "0068_inbound_media"
down_revision = "0067_canonical_phone"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE message_media (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL REFERENCES chat_messages(id) ON DELETE CASCADE,
            wamid VARCHAR(200) NOT NULL,
            provider_media_id VARCHAR(200),
            kind VARCHAR(16) NOT NULL,
            mime_type VARCHAR(100),
            byte_size INTEGER,
            filename VARCHAR(200),
            storage_key VARCHAR(200) UNIQUE,
            state VARCHAR(16) NOT NULL DEFAULT 'pending',
            detail TEXT,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT uq_message_media_tenant_wamid UNIQUE (tenant_id, wamid)
        );
        """
    )
    op.execute("CREATE INDEX ix_message_media_tenant_id ON message_media (tenant_id);")
    op.execute("CREATE INDEX ix_message_media_message_id ON message_media (message_id);")
    for statement in policy_statements("message_media", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS message_media;")
