"""A sequence has steps and exits

Three tables: the sequence, its ordered steps, and one row per subject per step.
Nothing is backfilled - a one-step automation is not a sequence, and turning one
into the other would change what an existing rule does.

Revision ID: 0100_sequences
Revises: 0099_portal_version
"""

from alembic import op
import sqlalchemy as sa

revision = "0100_sequences"
down_revision = "0099_portal_version"
branch_labels = None
depends_on = None

BYPASS = "bypass"
POLICY_NAME = "tenant_isolation"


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
        "sequences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("trigger", sa.String(length=40), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "name", name="uq_sequences_tenant_name"),
    )
    op.create_index("ix_sequences_id", "sequences", ["id"])
    op.create_index("ix_sequences_tenant_id", "sequences", ["tenant_id"])

    op.create_table(
        "sequence_steps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "sequence_id",
            sa.Integer(),
            sa.ForeignKey("sequences.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("wait_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("action", sa.String(length=40), nullable=False, server_default="send_template"),
        sa.Column("channel", sa.String(length=20), nullable=True),
        sa.Column(
            "template_id",
            sa.Integer(),
            sa.ForeignKey("whatsapp_templates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("task_title", sa.String(length=200), nullable=True),
        sa.UniqueConstraint("sequence_id", "position", name="uq_sequence_steps_position"),
        sa.CheckConstraint("wait_minutes >= 0", name="ck_sequence_steps_wait"),
    )
    op.create_index("ix_sequence_steps_sequence_id", "sequence_steps", ["sequence_id"])

    op.create_table(
        "sequence_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column(
            "sequence_id",
            sa.Integer(),
            sa.ForeignKey("sequences.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step_position", sa.Integer(), nullable=False),
        sa.Column("subject_type", sa.String(length=20), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("reason", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("ran_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('pending', 'done', 'skipped', 'failed', 'stopped')",
            name="ck_sequence_runs_state",
        ),
        sa.UniqueConstraint(
            "sequence_id", "subject_type", "subject_id", "step_position",
            name="uq_sequence_runs_step",
        ),
    )
    op.create_index("ix_sequence_runs_id", "sequence_runs", ["id"])
    op.create_index("ix_sequence_runs_tenant_id", "sequence_runs", ["tenant_id"])
    op.create_index("ix_sequence_runs_sequence_id", "sequence_runs", ["sequence_id"])
    op.create_index("ix_sequence_runs_due_at", "sequence_runs", ["due_at"])
    _isolate("sequences")
    _isolate("sequence_runs")


def downgrade() -> None:
    _unisolate("sequence_runs")
    _unisolate("sequences")
    op.drop_index("ix_sequence_runs_due_at", table_name="sequence_runs")
    op.drop_index("ix_sequence_runs_sequence_id", table_name="sequence_runs")
    op.drop_index("ix_sequence_runs_tenant_id", table_name="sequence_runs")
    op.drop_index("ix_sequence_runs_id", table_name="sequence_runs")
    op.drop_table("sequence_runs")
    op.drop_index("ix_sequence_steps_sequence_id", table_name="sequence_steps")
    op.drop_table("sequence_steps")
    op.drop_index("ix_sequences_tenant_id", table_name="sequences")
    op.drop_index("ix_sequences_id", table_name="sequences")
    op.drop_table("sequences")
