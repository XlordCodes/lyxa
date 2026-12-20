"""A deal carries its own notes and its own files

Two things every CRM a shop buys has, and this one had only next door:

- A note on the deal. The activities table already holds a note (channel
  'note'), and it can point at a contact or a lead - but not at a deal, so
  "why did this one stall" had nowhere to be written except the contact's
  record, where the next deal on the same customer reads it as if it were about
  them. activities.deal_id makes the note belong to the deal it is about.

- A file on the deal. A quote as a PDF, a signed PO, a photo of the site. The
  stored_files table and app/services/file_store.py already hold the bytes and
  are already used for expense receipts; deal_attachments is the link row, so
  there is one file store in this product rather than two.

Both links are SET NULL rather than CASCADE on the deal side, on purpose: a
deleted deal must not take the customer's history with it. The note stays
readable on the contact, and the file stays in the workspace's storage. Only the
link row on deal_attachments goes, because a link to a deal that no longer
exists is not a row anything can read.

Revision ID: 0073_deal_notes_and_files
Revises: 0072_deal_owner_and_forecast
"""

import sqlalchemy as sa
from alembic import op

from app.core.rls import drop_statements, policy_statements

revision = "0073_deal_notes_and_files"
down_revision = "0072_deal_owner_and_forecast"


def upgrade() -> None:
    # --- a note can be about a deal -------------------------------------
    op.add_column("activities", sa.Column("deal_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_activities_deal_id",
        "activities",
        "deals",
        ["deal_id"],
        ["id"],
        ondelete="SET NULL",
    )
    # "What was said about this deal, most recent first" is the query the deal
    # screen runs, so it gets the index the contact and lead columns already have.
    op.create_index("ix_activities_tenant_deal", "activities", ["tenant_id", "deal_id"])

    # --- a file can be attached to a deal -------------------------------
    op.create_table(
        "deal_attachments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("deal_id", sa.Integer(), nullable=False),
        sa.Column("file_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["deal_id"], ["deals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["file_id"], ["stored_files.id"], ondelete="CASCADE"),
        # The same file attached twice to the same deal is one row, not two.
        sa.UniqueConstraint("tenant_id", "deal_id", "file_id", name="uq_deal_attachments_tenant_deal_file"),
    )
    op.create_index("ix_deal_attachments_tenant", "deal_attachments", ["tenant_id"])
    op.create_index("ix_deal_attachments_tenant_deal", "deal_attachments", ["tenant_id", "deal_id"])

    # Every table carrying a tenant_id ships with a policy on it. A new table
    # without one is a table every workspace can read - the RLS test says so, and
    # this is the same call every other tenant table's migration makes.
    for statement in policy_statements("deal_attachments", "tenant_id"):
        op.execute(statement)


def downgrade() -> None:
    for statement in drop_statements("deal_attachments"):
        op.execute(statement)
    op.drop_index("ix_deal_attachments_tenant_deal", table_name="deal_attachments")
    op.drop_index("ix_deal_attachments_tenant", table_name="deal_attachments")
    op.drop_table("deal_attachments")
    op.drop_index("ix_activities_tenant_deal", table_name="activities")
    op.drop_constraint("fk_activities_deal_id", "activities", type_="foreignkey")
    op.drop_column("activities", "deal_id")
