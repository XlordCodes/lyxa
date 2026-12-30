"""A signup asks a question

One table. Signup makes a workspace from nothing and needs no session, so it is
the one route a script can call without limit; the challenge it now answers is
kept here rather than in the cache, because signup has to work whenever the
database does and not every deployment of this app has a cache.

No tenant column and no policy: a challenge exists before any workspace does, the
same as the tenants table itself.

Revision ID: 0102_signup_challenges
Revises: 0101_reports
"""

from alembic import op
import sqlalchemy as sa

revision = "0102_signup_challenges"
down_revision = "0101_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signup_challenges",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("answer_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    )
    # The sweeper reads by expiry; an unused challenge older than its window is
    # worth nothing and should be cheap to find.
    op.create_index(
        "ix_signup_challenges_expires_at", "signup_challenges", ["expires_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_signup_challenges_expires_at", table_name="signup_challenges")
    op.drop_table("signup_challenges")
