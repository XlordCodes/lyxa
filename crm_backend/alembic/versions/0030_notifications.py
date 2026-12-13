"""a record of what actually happened, for the person it happened to

Revision ID: 0030_notifications
Revises: 0029_invites
Create Date: 2026-12-13

In-app notifications. One row per recipient, carrying the workspace it belongs
to, what kind of thing happened, and a link to the thing itself.

Tenant-scoped like every other table, with ENABLE and FORCE: the app role owns
the tables, so FORCE is what makes the policy apply to it too. The recipient is
a second, narrower boundary and is enforced in the query, not here.

bulk_jobs also gains created_by. A campaign finishing is news for the person who
launched it, and until now nothing recorded who that was.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0030_notifications"
down_revision: Union[str, Sequence[str], None] = "0029_invites"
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
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=48), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("link", sa.String(length=255), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dedupe_key", sa.String(length=160), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "dedupe_key", name="uq_notifications_tenant_dedupe"
        ),
    )
    # The list a person opens: their own rows, newest first.
    op.create_index(
        "ix_notifications_recipient",
        "notifications",
        ["tenant_id", "user_id", "created_at"],
    )
    # The unread count, which is asked for on every poll and only ever looks at
    # unread rows.
    op.create_index(
        "ix_notifications_unread",
        "notifications",
        ["tenant_id", "user_id"],
        postgresql_where=sa.text("read_at IS NULL"),
    )

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE notifications ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE notifications FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON notifications\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )

    op.add_column("bulk_jobs", sa.Column("created_by", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_bulk_jobs_created_by",
        "bulk_jobs",
        "users",
        ["created_by"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_bulk_jobs_created_by", "bulk_jobs", type_="foreignkey")
    op.drop_column("bulk_jobs", "created_by")
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON notifications")
    op.execute("ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE notifications DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_notifications_unread", table_name="notifications")
    op.drop_index("ix_notifications_recipient", table_name="notifications")
    op.drop_table("notifications")
