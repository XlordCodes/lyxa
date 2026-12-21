# tests/unit/test_the_embedding_tag_matches_its_migration.py
"""
The tag the code writes and the tag the migration moved cannot drift apart.

An embedding row carries the model that produced it, and a search filters on the
model it was embedded with. If the code's tag and the migration's new tag ever
disagree, every existing vector becomes invisible to search and the assistant
answers from an empty index while the rows are still there.
"""

import re
from pathlib import Path

from app.services import local_embedding

BACKEND = Path(__file__).resolve().parents[2]
MIGRATION = BACKEND / "alembic" / "versions" / "0082_rename_the_embedding_tag.py"


def test_the_migration_moves_the_tag_the_code_writes():
    source = MIGRATION.read_text()
    new = re.search(r'^NEW = "([^"]+)"', source, re.MULTILINE).group(1)
    old = re.search(r'^OLD = "([^"]+)"', source, re.MULTILINE).group(1)

    assert local_embedding.MODEL_NAME == new, (
        f"the code writes {local_embedding.MODEL_NAME!r} and the migration moved the rows to "
        f"{new!r}: search would filter on a tag no row carries"
    )
    assert old != new
