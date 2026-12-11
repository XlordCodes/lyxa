"""whatsapp templates: what this workspace has, and what Meta said about it

Revision ID: 0018_whatsapp_templates
Revises: 0017_consent
Create Date: 2026-12-11

A send named a template string and found out from Meta whether it existed. A
rejection lived in Meta's console, so the person who wrote the template could
not see why it was refused. This table holds the workspace's own templates, the
status Meta reports, and Meta's rejection reason verbatim.

Statuses are Meta's vocabulary plus DRAFT for one written here and not yet
submitted. The unique constraint on (tenant_id, name, language) is the same rule
Meta applies to a duplicate submission, checked before the network call.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0018_whatsapp_templates"
down_revision: Union[str, Sequence[str], None] = "0017_consent"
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
        "whatsapp_templates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=512), nullable=False),
        sa.Column("language", sa.String(length=16), server_default="en_US", nullable=False),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="DRAFT", nullable=False),
        sa.Column("components", sa.JSON(), nullable=False),
        sa.Column("meta_template_id", sa.String(length=64), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'PENDING', 'APPROVED', 'REJECTED', 'PAUSED', 'DISABLED')",
            name="ck_whatsapp_templates_status",
        ),
        sa.CheckConstraint(
            "category IN ('MARKETING', 'UTILITY', 'AUTHENTICATION')",
            name="ck_whatsapp_templates_category",
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "name", "language", name="uq_whatsapp_templates_name_language"
        ),
    )
    op.create_index("ix_whatsapp_templates_tenant_id", "whatsapp_templates", ["tenant_id"])

    predicate = _predicate("tenant_id")
    op.execute("ALTER TABLE whatsapp_templates ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE whatsapp_templates FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY_NAME} ON whatsapp_templates\n"
        f"    USING ({predicate})\n"
        f"    WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON whatsapp_templates")
    op.execute("ALTER TABLE whatsapp_templates NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE whatsapp_templates DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_whatsapp_templates_tenant_id", table_name="whatsapp_templates")
    op.drop_table("whatsapp_templates")
