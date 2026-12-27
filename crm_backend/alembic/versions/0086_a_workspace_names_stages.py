"""a workspace names its own stages

The pipeline had six stages in code - in four places - and a CHECK constraint that
refused anything else. A business whose process is "Quoted, Sample sent, Awaiting PO,
Delivered, Paid" could not model it, which is the difference between a CRM somebody
uses and a demo.

So the stages become rows, one set per workspace, and the deals point at them. The six
that existed are seeded for every workspace in this migration, so nothing changes for
anyone on day one, and a workspace renames, reorders, adds and removes them afterwards.

The old string column goes in the same migration rather than sitting beside the new one:
two spellings of one fact is the defect this week was spent on, and a board that reads
one while a report reads the other is worse than no change at all.

Revision ID: 0086_a_workspace_names_stages
Revises: 0085_a_queued_campaign_is_dated
"""

from alembic import op
import sqlalchemy as sa

from app.core.rls import drop_statements, policy_statements

revision = "0086_a_workspace_names_stages"
down_revision = "0085_a_queued_campaign_is_dated"
branch_labels = None
depends_on = None

#: The six that were hard-coded, with the probabilities the code suggested.
DEFAULTS = (
    ("new", 10, False, False),
    ("qualified", 30, False, False),
    ("proposal", 50, False, False),
    ("negotiation", 70, False, False),
    ("won", 100, True, True),
    ("lost", 0, False, True),
)


def upgrade() -> None:
    op.create_table(
        "deal_stages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("probability", sa.SmallInteger(), nullable=True),
        sa.Column("is_won", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_closed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("position >= 0", name="ck_deal_stages_position"),
        sa.CheckConstraint(
            "probability IS NULL OR (probability >= 0 AND probability <= 100)",
            name="ck_deal_stages_probability_is_a_percentage",
        ),
        sa.CheckConstraint("NOT is_won OR is_closed", name="ck_deal_stages_won_is_closed"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_deal_stages_tenant_name"),
    )
    op.create_index("ix_deal_stages_tenant_id", "deal_stages", ["tenant_id"])
    op.create_index("ix_deal_stages_tenant_position", "deal_stages", ["tenant_id", "position"])

    # Tenant-scoped like every other table in this product: a stage list is one
    # business's process, and a row that leaked across workspaces would show one
    # company's vocabulary to another. The policy is the same one every tenant
    # table carries, from the single definition in app.core.rls.
    for statement in policy_statements("deal_stages", "tenant_id"):
        op.execute(statement)

    # A workspace cannot exist without a board, so the database is where that is
    # enforced. A trigger covers every way a tenant row can arrive - signup, a
    # restore, a script, a fixture that inserts with raw SQL - where seeding from
    # application code only covers the paths somebody remembered.
    #
    # SECURITY DEFINER because the rows belong to the new workspace and the caller
    # may be a role whose row level security policy does not cover a tenant that
    # did not exist a moment ago. The body writes six fixed rows for NEW.id and
    # reads nothing, so there is no input to smuggle.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION seed_deal_stages() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER AS $$
        BEGIN
            INSERT INTO deal_stages (tenant_id, name, position, probability, is_won, is_closed)
            VALUES
                (NEW.id, 'new', 0, 10, false, false),
                (NEW.id, 'qualified', 1, 30, false, false),
                (NEW.id, 'proposal', 2, 50, false, false),
                (NEW.id, 'negotiation', 3, 70, false, false),
                (NEW.id, 'won', 4, 100, true, true),
                (NEW.id, 'lost', 5, 0, false, true)
            ON CONFLICT (tenant_id, name) DO NOTHING;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER trg_seed_deal_stages
            AFTER INSERT ON tenants
            FOR EACH ROW EXECUTE FUNCTION seed_deal_stages();
        """
    )

    # Every workspace gets the six that existed, in order. Seeded here rather than
    # lazily in the app: a workspace with no stages would make every board empty and
    # every stage edit impossible, and "the migration forgot to seed" is not a state
    # a person can recover from.
    for position, (name, probability, is_won, is_closed) in enumerate(DEFAULTS):
        op.execute(
            sa.text(
                """
                INSERT INTO deal_stages (tenant_id, name, position, probability, is_won, is_closed)
                SELECT id, :name, :position, :probability, :is_won, :is_closed FROM tenants
                """
            ).bindparams(
                name=name,
                position=position,
                probability=probability,
                is_won=is_won,
                is_closed=is_closed,
            )
        )

    op.add_column("deals", sa.Column("stage_id", sa.Integer(), nullable=True))
    # Backfilled from the string the deal already carries, by name within its own
    # workspace. Every workspace was just seeded with all six, so every deal matches.
    op.execute(
        """
        UPDATE deals d
        SET stage_id = s.id
        FROM deal_stages s
        WHERE s.tenant_id = d.tenant_id AND s.name = d.stage
        """
    )
    unmatched = op.get_bind().execute(
        sa.text("SELECT count(*) FROM deals WHERE stage_id IS NULL")
    ).scalar()
    if unmatched:
        raise RuntimeError(
            f"{unmatched} deal(s) carry a stage that is not one of the six, so they cannot "
            "be given a stage row. Nothing has been committed. Fix the data and run again."
        )
    op.alter_column("deals", "stage_id", nullable=False)
    op.create_foreign_key(
        "fk_deals_stage_id", "deals", "deal_stages", ["stage_id"], ["id"], ondelete="RESTRICT"
    )
    op.create_index("ix_deals_stage_id", "deals", ["stage_id"])

    # One fact, one home: the string and the constraint that fixed its vocabulary go.
    op.drop_index("ix_deals_tenant_stage", table_name="deals")
    op.drop_constraint("ck_deals_stage", "deals", type_="check")
    op.drop_column("deals", "stage")
    op.create_index("ix_deals_tenant_stage", "deals", ["tenant_id", "stage_id"])


def downgrade() -> None:
    op.add_column("deals", sa.Column("stage", sa.String(length=20), nullable=True))
    op.execute("UPDATE deals d SET stage = s.name FROM deal_stages s WHERE s.id = d.stage_id")
    # A workspace that renamed its stages has names the old constraint refuses. The
    # old vocabulary is restored by mapping anything unrecognised to its nearest
    # default: a won stage to won, a closed one to lost, everything else to new. The
    # downgrade cannot preserve a custom process, and says so rather than failing.
    op.execute(
        """
        UPDATE deals d SET stage = CASE
            WHEN s.is_won THEN 'won'
            WHEN s.is_closed THEN 'lost'
            ELSE 'new'
        END
        FROM deal_stages s
        WHERE s.id = d.stage_id AND d.stage NOT IN
            ('new', 'qualified', 'proposal', 'negotiation', 'won', 'lost')
        """
    )
    op.alter_column("deals", "stage", nullable=False, server_default=sa.text("'new'"))
    op.create_check_constraint(
        "ck_deals_stage",
        "deals",
        "stage IN ('new', 'qualified', 'proposal', 'negotiation', 'won', 'lost')",
    )
    op.drop_index("ix_deals_tenant_stage", table_name="deals")
    op.create_index("ix_deals_tenant_stage", "deals", ["tenant_id", "stage"])
    op.drop_index("ix_deals_stage_id", table_name="deals")
    op.drop_constraint("fk_deals_stage_id", "deals", type_="foreignkey")
    op.drop_column("deals", "stage_id")
    op.execute("DROP TRIGGER IF EXISTS trg_seed_deal_stages ON tenants")
    op.execute("DROP FUNCTION IF EXISTS seed_deal_stages()")
    for statement in drop_statements("deal_stages"):
        op.execute(statement)
    op.drop_index("ix_deal_stages_tenant_position", table_name="deal_stages")
    op.drop_index("ix_deal_stages_tenant_id", table_name="deal_stages")
    op.drop_table("deal_stages")
