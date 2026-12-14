"""a full-text index so search reads messages instead of the workspace

Revision ID: 0041_message_search_index
Revises: 0040_saved_replies
Create Date: 2026-12-14

Searching what customers said needs to look inside message bodies. Measured on
100,000 messages in one workspace, newest first, twenty rows:

    typing "deliv"        pg_trgm 12.0 ms   full-text 4.7 ms
    typing "delivery dat" pg_trgm  9.5 ms   full-text 3.5 ms
    "invoice"             pg_trgm  3.9 ms   full-text 1.9 ms
    "priya"               pg_trgm  4.8 ms   full-text 2.9 ms

Full text wins on time and on size (1.6 MB against 4.3 MB), and the `simple`
configuration is the right one for this data: WhatsApp messages mix English,
transliterated Hindi and product codes, and stemming English words would mangle
the rest. Prefix matching on the last token (`deliv:*`) is what makes it usable
while somebody is still typing, which is the case the box is for.

The expression index is what the query has to match exactly, so the service
builds the tsvector the same way, with 'simple'.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0041_message_search_index"
down_revision: Union[str, Sequence[str], None] = "0040_saved_replies"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX ix_chat_messages_text_fts ON chat_messages "
        "USING gin (to_tsvector('simple', text))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chat_messages_text_fts")
