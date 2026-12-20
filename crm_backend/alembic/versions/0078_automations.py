"""Trigger, wait, send

Two tables: the rule a workspace wrote, and one row per record it fired for. The
run row carries its own state and the sentence that explains it, so a message
that was not sent says why on the row rather than nowhere.

Rules are OFF when created. Nothing in this product starts messaging a customer
because a migration ran.

Revision ID: 0078_automations
Revises: 0077_lead_status_default
"""

import sqlalchemy as sa
from alembic import op

from app.core.rls import drop_statements, policy_statements

revision = "0078_automations"
down_revision = "0077_lead_status_default"


def upgrade() -> None:
    op.create_table(
        "automations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("trigger", sa.String(40), nullable=False),
        sa.Column("wait_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("channel", sa.String(20), nullable=True),
        sa.Column("template_id", sa.Integer(), sa.ForeignKey("whatsapp_templates.id", ondelete="SET NULL"), nullable=True),
        sa.Column("task_title", sa.String(200), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("wait_minutes >= 0", name="ck_automations_wait"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_automations_tenant_name"),
    )
    op.create_index("ix_automations_tenant_id", "automations", ["tenant_id"])

    op.create_table(
        "automation_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("automation_id", sa.Integer(), sa.ForeignKey("automations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject_type", sa.String(20), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("reason", sa.String(300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("ran_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('pending', 'done', 'skipped', 'failed')", name="ck_automation_runs_state"
        ),
        sa.UniqueConstraint(
            "automation_id", "subject_type", "subject_id", name="uq_automation_runs_subject"
        ),
    )
    op.create_index("ix_automation_runs_tenant_id", "automation_runs", ["tenant_id"])
    op.create_index("ix_automation_runs_automation_id", "automation_runs", ["automation_id"])
    op.create_index("ix_automation_runs_due_at", "automation_runs", ["due_at"])

    for table in ("automations", "automation_runs"):
        for statement in policy_statements(table, "tenant_id"):
            op.execute(statement)


def downgrade() -> None:
    for table in ("automation_runs", "automations"):
        for statement in drop_statements(table):
            op.execute(statement)
    op.drop_index("ix_automation_runs_due_at", table_name="automation_runs")
    op.drop_index("ix_automation_runs_automation_id", table_name="automation_runs")
    op.drop_index("ix_automation_runs_tenant_id", table_name="automation_runs")
    op.drop_table("automation_runs")
    op.drop_index("ix_automations_tenant_id", table_name="automations")
    op.drop_table("automations")
