"""A form a shop can put on its own website

The first endpoint in this product that anybody on the internet can write to, so
the table and the rules around it arrive together.

A workspace has at most one capture form. It is OFF when it is created, and it
stays off until somebody in the workspace turns it on: an automation that starts
accepting strangers' details because a migration defaulted it on is the shape of
mistake this product keeps finding. The token is what appears in the form's
action URL, so it is the only secret, and rotating it is how a shop stops a form
that got scraped.

Nothing here identifies the workspace from the outside: the token maps to a
tenant, and a token that matches nothing answers exactly what a token that
matches does.

Revision ID: 0075_lead_capture_form
Revises: 0074_backfill_deal_probability
"""

import sqlalchemy as sa
from alembic import op

from app.core.rls import drop_statements, policy_statements

revision = "0075_lead_capture_form"
down_revision = "0074_backfill_deal_probability"


def upgrade() -> None:
    op.create_table(
        "lead_capture_forms",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("token", sa.String(64), nullable=False),
        sa.Column("label", sa.String(120), nullable=False, server_default="Website form"),
        #: Off until a workspace says otherwise. Not a default anyone inherits.
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        # One form per workspace: a second one would be a second URL to remember
        # and a second thing to turn off.
        sa.UniqueConstraint("tenant_id", name="uq_lead_capture_forms_tenant"),
        sa.UniqueConstraint("token", name="uq_lead_capture_forms_token"),
    )
    op.create_index("ix_lead_capture_forms_token", "lead_capture_forms", ["token"])

    for statement in policy_statements("lead_capture_forms", "tenant_id"):
        op.execute(statement)

    # A lead that arrives from a form is not an import, not a person typing it in
    # and not an API caller, so the source list has to say so rather than the
    # form borrowing one of the three and making every later report wrong.
    op.drop_constraint("ck_lead_provenance_source", "lead_provenance", type_="check")
    op.create_check_constraint(
        "ck_lead_provenance_source",
        "lead_provenance",
        "source IN ('csv_import', 'manual', 'api', 'web_form')",
    )


def downgrade() -> None:
    op.execute("UPDATE lead_provenance SET source = 'api' WHERE source = 'web_form'")
    op.drop_constraint("ck_lead_provenance_source", "lead_provenance", type_="check")
    op.create_check_constraint(
        "ck_lead_provenance_source",
        "lead_provenance",
        "source IN ('csv_import', 'manual', 'api')",
    )
    for statement in drop_statements("lead_capture_forms"):
        op.execute(statement)
    op.drop_index("ix_lead_capture_forms_token", table_name="lead_capture_forms")
    op.drop_table("lead_capture_forms")
