"""deal stage

Revision ID: 0004_deal_stage
Revises: 0003_workspace_currency
Create Date: 2026-12-11

A deal had no stage. Every deal the product created was a row with a value and a
lead, and there was no way to say where it was in the pipeline, so a deals board
had nothing to group by and no deal could be marked won or lost.

This adds the column with a fixed set of values enforced by the database, an
index for the board's grouping, and backfills what already exists.

Why 'new' is the defensible backfill: every existing deal was created by
converting a lead moments earlier, and nothing in the system ever moved one
onwards, because there was no stage to move. 'new' is what those rows are. Any
other value would be inventing a history nobody recorded.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_deal_stage"
down_revision: Union[str, Sequence[str], None] = "0003_workspace_currency"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STAGES = ("new", "qualified", "proposal", "negotiation", "won", "lost")


def upgrade() -> None:
    # 1. Nullable first, so the statement works on a populated table.
    op.add_column("deals", sa.Column("stage", sa.String(length=20), nullable=True))

    # 2. Every existing deal was created by a conversion and never moved.
    op.execute("UPDATE deals SET stage = 'new' WHERE stage IS NULL")

    # 3. No deal without a stage, and a new one starts at the beginning.
    op.alter_column(
        "deals",
        "stage",
        existing_type=sa.String(length=20),
        nullable=False,
        server_default="new",
    )

    # 4. The fixed set lives in the database too, so a bug or a script cannot
    #    write a stage the board does not have a column for.
    values = ", ".join(f"'{stage}'" for stage in STAGES)
    op.create_check_constraint("ck_deals_stage", "deals", f"stage IN ({values})")

    # 5. The board groups by stage inside one workspace.
    op.create_index("ix_deals_tenant_stage", "deals", ["tenant_id", "stage"])


def downgrade() -> None:
    op.drop_index("ix_deals_tenant_stage", table_name="deals")
    op.drop_constraint("ck_deals_stage", "deals", type_="check")
    op.drop_column("deals", "stage")
