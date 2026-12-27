"""
A workspace's stages, by the name a person would use for them.

Deals name their stage by id now - the stages are rows, so there is no fixed
vocabulary a fixture can write down. A test that wants "qualified" asks for it by
name and gets the row this workspace actually has, which is also what lets a test
rename a stage and check the rest of the product follows.
"""

from typing import Optional

from sqlalchemy.orm import Session


def stage_id_for(session: Session, tenant_id: int, name: str) -> int:
    """The id of this workspace's stage called ``name``."""
    from app.services import deal_stages

    row = deal_stages.stage_named(session, tenant_id, name)
    assert row is not None, f"this workspace has no stage called {name!r}"
    return row.id
