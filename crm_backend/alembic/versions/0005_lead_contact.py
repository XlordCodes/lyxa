"""lead contact link

Revision ID: 0005_lead_contact
Revises: 0004_deal_stage
Create Date: 2026-12-11

Contacts and leads were two separate records with nothing joining them, so a
deal could name its lead but never the customer it is for, and the same person
could exist twice with no sign they were one person.

This adds leads.contact_id: nullable, no backfill, and a foreign key that
includes the tenant, so a lead cannot point at another workspace's contact even
if the application layer is bypassed.

Why nullable and why no backfill: existing leads genuinely do not record which
contact they are. Matching them on email or phone would look right in a demo and
merge two different people the first time a shared number appears in real data.
A missing link is honest; a guessed one is not.

The composite foreign key needs a unique key to point at, hence the unique
constraint on contacts (tenant_id, id). It is implied by the primary key and it
is what makes the tenant part of the reference.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_lead_contact"
down_revision: Union[str, Sequence[str], None] = "0004_deal_stage"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. The reference target: a contact identified inside its workspace.
    op.create_unique_constraint("uq_contacts_tenant_id_id", "contacts", ["tenant_id", "id"])

    # 2. The link. Nullable: a lead that does not name a contact is a real
    #    thing, and every existing lead is one.
    op.add_column("leads", sa.Column("contact_id", sa.Integer(), nullable=True))

    # 3. Tenant-scoped reference. NO ACTION on delete on purpose: the contact
    #    route clears these links in the same transaction, and a delete that
    #    would orphan a lead fails loudly instead of silently.
    op.create_foreign_key(
        "fk_leads_contact_same_tenant",
        "leads",
        "contacts",
        ["tenant_id", "contact_id"],
        ["tenant_id", "id"],
    )

    # 4. "Which leads belong to this contact" is the lookup both the contact
    #    screen and the delete path make.
    op.create_index("ix_leads_contact_id", "leads", ["contact_id"])


def downgrade() -> None:
    op.drop_index("ix_leads_contact_id", table_name="leads")
    op.drop_constraint("fk_leads_contact_same_tenant", "leads", type_="foreignkey")
    op.drop_column("leads", "contact_id")
    op.drop_constraint("uq_contacts_tenant_id_id", "contacts", type_="unique")
