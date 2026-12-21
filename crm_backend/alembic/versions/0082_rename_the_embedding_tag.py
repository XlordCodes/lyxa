# alembic/versions/0082_rename_the_embedding_tag.py
"""
The local embedding model's tag follows the product's name.

The tag is stored beside every embedding because two vectors from two models are
not comparable, and a query filters on the model it was embedded with. Renaming
the tag in code alone would make every existing row look like it came from a
model that no longer exists: search would filter on the new tag, match nothing,
and quietly answer from an empty index.

The model itself is unchanged - same hashing, same 1536 dimensions, same output
for the same text - so this is a rename of the label, not a re-embed. Moving the
tag is the honest fix; re-embedding would spend the workspace's AI budget to
recompute answers that are already correct.

Rows embedded with the provider's model (``text-embedding-3-small``) are not
touched: they were never this tag and their vectors are not this model's.
"""

import sqlalchemy as sa
from alembic import op

revision = "0082_rename_the_embedding_tag"
down_revision = "0081_revisit_alerts_switch"

OLD = "northstar-local-hash-1536"
NEW = "lyxa-local-hash-1536"


def upgrade() -> None:
    op.execute(
        sa.text("UPDATE embeddings SET model = :new WHERE model = :old").bindparams(
            new=NEW, old=OLD
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text("UPDATE embeddings SET model = :old WHERE model = :new").bindparams(
            new=NEW, old=OLD
        )
    )
