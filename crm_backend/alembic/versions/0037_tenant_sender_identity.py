"""a workspace's own sender identity

Revision ID: 0037_sender_identity
Revises: 0036_tenant_everywhere
Create Date: 2026-12-13

Until now every email left as one platform constant, "onboarding@resend.dev",
whatever workspace sent it and whether or not that workspace had brought its own
Resend key. A recipient could not tell which business wrote to them, and a
workspace with its own key could not send at all: Resend refuses a From address
on a domain the sending account has not verified.

Two columns, both optional:

- email_from_address: the address the workspace sends from. Only meaningful when
  the workspace has its own Resend key, because only then has it verified a
  domain in its own account. NULL means it sends on the platform identity.
- email_from_name: the display name the workspace wants recipients to see. NULL
  means its workspace name.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0037_sender_identity"
down_revision: Union[str, Sequence[str], None] = "0036_tenant_everywhere"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("email_from_address", sa.String(length=254), nullable=True))
    op.add_column("tenants", sa.Column("email_from_name", sa.String(length=120), nullable=True))


def downgrade() -> None:
    op.drop_column("tenants", "email_from_name")
    op.drop_column("tenants", "email_from_address")
