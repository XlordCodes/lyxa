"""Backfill the stored probability on the deals that were already open

Probability arrived in 0072 and is stored, so the forecast reads one number per
deal instead of working it out from the stage. Every deal created before 0072
has nothing stored, which means the first forecast anyone opens reads zero on
212 real deals and looks broken rather than empty.

So this sets the stored number from the stage, once, for deals that are still
open - the same suggestion creation makes, from the same table in
app/schemas/crm.py (new 10, qualified 30, proposal 50, negotiation 70).

Two deliberate limits:

- Open deals only. A won deal is not 100% likely to close, it has closed, and a
  lost one is not 0% likely, it is gone; writing either would put a probability
  on a row that no longer has an outcome to be uncertain about.
- Only rows where nothing is stored. A rep who has already set a number by hand
  keeps it: this migration fills a blank, it does not correct anyone.

It is a one-time backfill and it is safe to run twice: the WHERE clause means the
second run touches nothing.

Revision ID: 0074_backfill_deal_probability
Revises: 0073_deal_notes_and_files
"""

from alembic import op

revision = "0074_backfill_deal_probability"
down_revision = "0073_deal_notes_and_files"

#: The stage's suggestion, copied from app/schemas/crm.py at the time of writing.
#: A migration is a fact about a moment in the past, so it carries the numbers it
#: wrote rather than importing a table that may move later.
OPEN_STAGE_PROBABILITY = {
    "new": 10,
    "qualified": 30,
    "proposal": 50,
    "negotiation": 70,
}


def upgrade() -> None:
    for stage, probability in OPEN_STAGE_PROBABILITY.items():
        op.execute(
            f"UPDATE deals SET probability = {probability} "
            f"WHERE stage = '{stage}' AND probability IS NULL"
        )


def downgrade() -> None:
    # Nothing to undo: the rows this filled are indistinguishable from a rep
    # having typed the same number, and clearing them again would throw away
    # numbers that may since have been set by hand.
    pass
