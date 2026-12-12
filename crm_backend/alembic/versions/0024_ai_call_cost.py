"""what an AI call cost, in whole paise

Revision ID: 0024_ai_call_cost
Revises: 0023_idempotency_keys
Create Date: 2026-12-12

The audit asks for AI spend to be capped in rupees per tenant. A cap needs a
number to cap: today the call record says which model answered and how long it
took, not how many tokens it used or what that cost.

Cost is stored in whole paise, never a float, for the same reason invoices are.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0024_ai_call_cost"
down_revision: Union[str, Sequence[str], None] = "0023_idempotency_keys"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("ai_calls", sa.Column("prompt_tokens", sa.Integer(), nullable=True))
    op.add_column("ai_calls", sa.Column("completion_tokens", sa.Integer(), nullable=True))
    op.add_column("ai_calls", sa.Column("cost_paise", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("ai_calls", "cost_paise")
    op.drop_column("ai_calls", "completion_tokens")
    op.drop_column("ai_calls", "prompt_tokens")
