"""workspace modules: which parts of the product this workspace uses

Revision ID: 0019_workspace_modules
Revises: 0018_whatsapp_templates
Create Date: 2026-12-12

A supermarket does not run a pipeline. Until now every workspace got every
screen and every endpoint, so a retailer's assistant could be asked about deals
that will never exist.

One row per (workspace, module) where someone made a choice; no rows means every
module, which is what existing workspaces have and what they keep. The table is
tenant-scoped like every other, with the same policy.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0019_workspace_modules"
down_revision: Union[str, Sequence[str], None] = "0018_whatsapp_templates"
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
        "workspace_modules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("module", sa.String(length=32), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "module", name="uq_workspace_modules_tenant_module"),
    )
    op.create_index("ix_workspace_modules_tenant_id", "workspace_modules", ["tenant_id"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE workspace_modules ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE workspace_modules FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON workspace_modules\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON workspace_modules")
    op.execute("ALTER TABLE workspace_modules NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE workspace_modules DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_workspace_modules_tenant_id", table_name="workspace_modules")
    op.drop_table("workspace_modules")
