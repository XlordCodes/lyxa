"""tags on contacts and deals

The cheapest grouping there is: a label somebody puts on a record, rather than a
rule the server evaluates. A segment answers "everyone in Chennai"; a tag answers
"the people I met at the trade fair", which no rule can say.

Two tables. `tags` is the label in a workspace, unique on the lowercased name, so
two spellings of one word are one tag. `tag_links` is one tag on one record, unique
on the pair, so attaching twice is the same fact rather than two rows that make the
count wrong. record_id is not a foreign key: one column points at contacts and at
deals, and the service checks the record is in the workspace before writing.

Revision ID: 0095_tags_on_records
Revises: 0094_last_progress_marker
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0095_tags_on_records"
down_revision: Union[str, None] = "0094_last_progress_marker"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

POLICY_NAME = "tenant_isolation"
BYPASS = "bypass"


def _predicate(column: str) -> str:
    setting = "NULLIF(current_setting('app.current_tenant', true), '')"
    branches = [
        f"{setting} = '{BYPASS}'",
        f"{column} = NULLIF({setting}, '{BYPASS}')::int",
    ]
    return "\n            OR ".join(branches)


def _isolate(table: str) -> None:
    predicate = _predicate("tenant_id")
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON {table}\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def _unisolate(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table}")
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.create_table(
        "tags",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=48), nullable=False),
        sa.Column(
            "created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_tags_tenant_id", "tags", ["tenant_id"])
    # One name per workspace, whatever the case it was typed in.
    op.create_index("uq_tags_tenant_name", "tags", ["tenant_id", sa.text("lower(name)")], unique=True)

    op.create_table(
        "tag_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tag_id",
            sa.Integer(),
            sa.ForeignKey("tags.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entity", sa.String(length=16), nullable=False),
        sa.Column("record_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "tag_id", "entity", "record_id", name="uq_tag_link_once"),
    )
    op.create_index("ix_tag_links_tenant_id", "tag_links", ["tenant_id"])
    op.create_index("ix_tag_links_tag_id", "tag_links", ["tag_id"])
    op.create_index("ix_tag_links_record", "tag_links", ["tenant_id", "entity", "record_id"])

    _isolate("tags")
    _isolate("tag_links")


def downgrade() -> None:
    _unisolate("tag_links")
    _unisolate("tags")
    op.drop_index("ix_tag_links_record", table_name="tag_links")
    op.drop_index("ix_tag_links_tag_id", table_name="tag_links")
    op.drop_index("ix_tag_links_tenant_id", table_name="tag_links")
    op.drop_table("tag_links")
    op.drop_index("uq_tags_tenant_name", table_name="tags")
    op.drop_index("ix_tags_tenant_id", table_name="tags")
    op.drop_table("tags")
