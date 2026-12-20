"""lead provenance: the webhook door

Revision ID: 0079_webhook_door
Revises: 0078
Create Date: 2026-12-20

A lead can now arrive through a JSON webhook as well as the hosted form, and the
receipt that says where it came from has to be able to name that door. The
constraint is the whole point of the column - a source the product does not have
should be refused by the database rather than stored as a string nobody can
explain later - so this widens it rather than dropping it.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0079_webhook_door"
down_revision: Union[str, None] = "0078_automations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_lead_provenance_source", "lead_provenance", type_="check")
    op.create_check_constraint(
        "ck_lead_provenance_source",
        "lead_provenance",
        "source IN ('csv_import', 'manual', 'api', 'web_form', 'webhook')",
    )


def downgrade() -> None:
    # A row written through the webhook door would violate the narrower
    # constraint, so it goes back to being the door that existed before: the
    # rows are relabelled rather than deleted, because deleting somebody's
    # enquiry to satisfy a downgrade is worse than an imprecise label.
    op.execute("UPDATE lead_provenance SET source = 'web_form' WHERE source = 'webhook'")
    op.drop_constraint("ck_lead_provenance_source", "lead_provenance", type_="check")
    op.create_check_constraint(
        "ck_lead_provenance_source",
        "lead_provenance",
        "source IN ('csv_import', 'manual', 'api', 'web_form')",
    )
