"""one conversation per customer: merge the threads the 30-minute window split

Revision ID: 0011_merge_conversations
Revises: 0010_ai_conversation
Create Date: 2026-12-11

Conversation creation used to open a new thread whenever more than 30 minutes
had passed since the last message, so one customer's history was scattered
across as many conversations as they had taken breaks. The window is gone from
the code; this merges what it already left behind.

Per (tenant_id, customer_number): the newest conversation is kept, the older
ones have their messages re-pointed at it, its ``last_message_at`` becomes the
newest of the group, and the emptied rows are deleted.

This is safe to do now and would not be later: there are no real tenants, so
the only rows it touches are test data. Left until there were customers, it
would be a data repair on someone else's live records.

Every merge is recorded in ``conversation_merges`` with the ids of the messages
it moved, which is what makes ``downgrade`` able to put the split back exactly.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0011_merge_conversations"
down_revision: Union[str, Sequence[str], None] = "0010_ai_conversation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"


def _predicate(column: str) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [f"{setting} = '{BYPASS}'"]
    branches.append(f"{column} = NULLIF({setting}, '{BYPASS}')::int")
    return "\n            OR ".join(branches)


def upgrade() -> None:
    # Every tenant-scoped table here is FORCE ROW LEVEL SECURITY, so a
    # migration that reads across tenants has to say so.
    op.execute(f"SET LOCAL app.current_tenant = '{BYPASS}'")

    op.create_table(
        "conversation_merges",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("customer_number", sa.String(), nullable=False),
        sa.Column("kept_conversation_id", sa.Integer(), nullable=False),
        sa.Column("merged_conversation_id", sa.Integer(), nullable=False),
        sa.Column("message_ids", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column("kept_last_message_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("merged_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("merged_last_message_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("merged_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_conversation_merges_tenant_id", "conversation_merges", ["tenant_id"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE conversation_merges ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE conversation_merges FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON conversation_merges\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )

    bind = op.get_bind()
    groups = bind.execute(
        sa.text(
            """
            SELECT tenant_id, customer_number, array_agg(id ORDER BY id DESC) AS ids
            FROM conversations
            GROUP BY tenant_id, customer_number
            HAVING count(*) > 1
            """
        )
    ).fetchall()

    merged_conversations = 0
    moved_messages = 0

    for tenant_id, customer_number, ids in groups:
        keep, duplicates = ids[0], ids[1:]
        # The kept conversation's own last_message_at is about to be overwritten
        # with the newest of the group, so the old value is logged with it.
        kept_last = bind.execute(
            sa.text("SELECT last_message_at FROM conversations WHERE id = :c"),
            {"c": keep},
        ).scalar()

        for duplicate in duplicates:
            message_ids = [
                row[0]
                for row in bind.execute(
                    sa.text("SELECT id FROM chat_messages WHERE conversation_id = :c ORDER BY id"),
                    {"c": duplicate},
                )
            ]
            was = bind.execute(
                sa.text("SELECT created_at, last_message_at FROM conversations WHERE id = :c"),
                {"c": duplicate},
            ).fetchone()

            bind.execute(
                sa.text(
                    """
                    INSERT INTO conversation_merges (
                        tenant_id, customer_number, kept_conversation_id, merged_conversation_id,
                        message_ids, kept_last_message_at, merged_created_at, merged_last_message_at
                    ) VALUES (
                        :tenant_id, :customer_number, :keep, :merged,
                        :message_ids, :kept_last, :created_at, :last_message_at
                    )
                    """
                ),
                {
                    "tenant_id": tenant_id,
                    "customer_number": customer_number,
                    "keep": keep,
                    "merged": duplicate,
                    "message_ids": message_ids,
                    "kept_last": kept_last,
                    "created_at": was[0] if was else None,
                    "last_message_at": was[1] if was else None,
                },
            )

            result = bind.execute(
                sa.text("UPDATE chat_messages SET conversation_id = :keep WHERE conversation_id = :merged"),
                {"keep": keep, "merged": duplicate},
            )
            moved_messages += result.rowcount or 0
            merged_conversations += 1

        newest = bind.execute(
            sa.text("SELECT max(last_message_at) FROM conversations WHERE id = ANY(:ids)"),
            {"ids": ids},
        ).scalar()
        if newest is not None:
            bind.execute(
                sa.text("UPDATE conversations SET last_message_at = :newest WHERE id = :keep"),
                {"newest": newest, "keep": keep},
            )

        bind.execute(
            sa.text("DELETE FROM conversations WHERE id = ANY(:ids)"),
            {"ids": duplicates},
        )

    print(
        f"[0011] merged {merged_conversations} conversation(s) into "
        f"{len(groups)} kept, moving {moved_messages} message(s)"
    )


def downgrade() -> None:
    """Put the split back, exactly as the log recorded it."""
    op.execute(f"SET LOCAL app.current_tenant = '{BYPASS}'")

    bind = op.get_bind()
    merges = bind.execute(
        sa.text(
            """
            SELECT id, tenant_id, customer_number, kept_conversation_id, merged_conversation_id,
                   message_ids, kept_last_message_at, merged_created_at, merged_last_message_at
            FROM conversation_merges
            ORDER BY id DESC
            """
        )
    ).fetchall()

    for _, tenant_id, customer_number, kept_id, merged_id, message_ids, kept_last, created_at, last_message_at in merges:
        if kept_last is not None:
            bind.execute(
                sa.text("UPDATE conversations SET last_message_at = :last WHERE id = :id"),
                {"last": kept_last, "id": kept_id},
            )
        bind.execute(
            sa.text(
                """
                INSERT INTO conversations (id, tenant_id, customer_number, created_at, last_message_at)
                VALUES (:id, :tenant_id, :customer_number, COALESCE(:created_at, now()), COALESCE(:last_message_at, now()))
                """
            ),
            {
                "id": merged_id,
                "tenant_id": tenant_id,
                "customer_number": customer_number,
                "created_at": created_at,
                "last_message_at": last_message_at,
            },
        )
        if message_ids:
            bind.execute(
                sa.text("UPDATE chat_messages SET conversation_id = :merged WHERE id = ANY(:ids)"),
                {"merged": merged_id, "ids": list(message_ids)},
            )

    # The restored rows carry ids from before the merge, so the sequence has to
    # move past them or the next conversation reuses one.
    bind.execute(
        sa.text(
            "SELECT setval(pg_get_serial_sequence('conversations', 'id'), "
            "COALESCE((SELECT max(id) FROM conversations), 1))"
        )
    )

    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON conversation_merges")
    op.execute("ALTER TABLE conversation_merges NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE conversation_merges DISABLE ROW LEVEL SECURITY")
    op.execute("DROP INDEX IF EXISTS ix_conversation_merges_tenant_id")
    op.drop_table("conversation_merges")
