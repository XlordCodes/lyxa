"""a workspace defines its fields

Contacts and companies carry a custom_fields JSON column, and that is where the
values stay: it is what the lists, the exports and the segment builder already
read. What was missing is the definition - which keys exist, what each one holds,
and what a valid value looks like. Without it a key is a guess and a value is a
string of unknown shape.

Tenant-scoped like every other table: FORCE ROW LEVEL SECURITY with the same
tenant_isolation policy. A field is soft-deleted, because deleting the definition
must not delete what a workspace recorded under it.

Revision ID: 0090_a_workspace_defines_fields
Revises: 0089_a_state_is_single_use
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0090_a_workspace_defines_fields"
down_revision: Union[str, None] = "0089_a_state_is_single_use"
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


def upgrade() -> None:
    op.create_table(
        "custom_field_definitions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entity", sa.String(length=16), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("field_type", sa.String(length=16), nullable=False),
        sa.Column("options", postgresql.JSONB(), nullable=True),
        sa.Column("required", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_custom_field_definitions_tenant_id", "custom_field_definitions", ["tenant_id"])
    op.create_index(
        "ix_custom_field_definitions_tenant_entity", "custom_field_definitions", ["tenant_id", "entity"]
    )
    # One key per record type per workspace among the live definitions.
    op.create_index(
        "uq_custom_field_definitions_tenant_entity_key",
        "custom_field_definitions",
        ["tenant_id", "entity", "key"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE custom_field_definitions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE custom_field_definitions FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON custom_field_definitions\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON custom_field_definitions")
    op.execute("ALTER TABLE custom_field_definitions NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE custom_field_definitions DISABLE ROW LEVEL SECURITY")
    op.drop_index("uq_custom_field_definitions_tenant_entity_key", table_name="custom_field_definitions")
    op.drop_index("ix_custom_field_definitions_tenant_entity", table_name="custom_field_definitions")
    op.drop_index("ix_custom_field_definitions_tenant_id", table_name="custom_field_definitions")
    op.drop_table("custom_field_definitions")
