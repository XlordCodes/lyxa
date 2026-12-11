"""ingest keys

Revision ID: 0008_ingest_keys
Revises: 0007_activities
Create Date: 2026-12-11

The credential that lets the outside world put a message into one workspace: a
forward-to address a mail provider posts to, a calendar feed poller, a script.

Only the hash of the secret is stored, plus a short prefix so a person can tell
two keys apart. Revoking sets revoked_at; rotating issues a new row and revokes
the old one. The row is tenant-scoped with the same FORCE RLS policy as every
other table, so a key cannot be read or used across a workspace boundary even if
a query forgets the filter.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008_ingest_keys"
down_revision: Union[str, Sequence[str], None] = "0007_activities"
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
        "ingest_keys",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("feed_url", sa.String(length=1000), nullable=True),
        sa.Column("feed_last_polled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("feed_last_error", sa.String(length=300), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ingest_keys_id", "ingest_keys", ["id"])
    op.create_index("ix_ingest_keys_tenant_id", "ingest_keys", ["tenant_id"])
    # Resolving a key starts from the prefix, which is what the request carries.
    op.create_index("ix_ingest_keys_prefix", "ingest_keys", ["prefix"])
    op.create_index("ix_ingest_keys_tenant_prefix", "ingest_keys", ["tenant_id", "prefix"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE ingest_keys ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ingest_keys FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON ingest_keys\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON ingest_keys")
    op.execute("ALTER TABLE ingest_keys NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ingest_keys DISABLE ROW LEVEL SECURITY")
    op.execute("DROP INDEX IF EXISTS ix_ingest_keys_tenant_prefix")
    op.execute("DROP INDEX IF EXISTS ix_ingest_keys_prefix")
    op.execute("DROP INDEX IF EXISTS ix_ingest_keys_tenant_id")
    op.execute("DROP INDEX IF EXISTS ix_ingest_keys_id")
    op.drop_table("ingest_keys")
