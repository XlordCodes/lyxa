"""payment provider credentials on the workspace

Revision ID: 0050_payments_provider
Revises: 0049_quotes
Create Date: 2026-12-16

The workspace's own payment provider, stored the same way its Resend and WhatsApp
credentials are: the two secrets are Fernet tokens, and the provider name is a
plain column because it is a choice, not a secret.

Nullable on purpose. A workspace that has not connected a provider still gets the
pay page - it says the business has not switched online payment on - rather than
a link that pretends to take a card.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0050_payments_provider"
down_revision: Union[str, Sequence[str], None] = "0049_quotes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE tenants
            ADD COLUMN payments_provider VARCHAR(24),
            ADD COLUMN payments_key_id VARCHAR(120),
            ADD COLUMN payments_key_secret VARCHAR,
            ADD COLUMN payments_webhook_secret VARCHAR;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE tenants
            DROP COLUMN IF EXISTS payments_webhook_secret,
            DROP COLUMN IF EXISTS payments_key_secret,
            DROP COLUMN IF EXISTS payments_key_id,
            DROP COLUMN IF EXISTS payments_provider;
        """
    )
