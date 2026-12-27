# app/services/deal_stages.py
"""
The stages a workspace sells through, in one place.

Before this, the six stages were spelled four times - in the schema, in the importer,
in the assistant's tool list, and as a closed-set tuple in the service - and a CHECK
constraint fixed the vocabulary in the database. Every one of those had to agree, and
none of them could be changed by the business using the product.

Now there is one source: the rows. This module is the only way the rest of the code
asks about stages, so "which stages exist", "which one is closed" and "what does this
workspace call it" have one answer each.
"""

from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.crm import DealStage

#: What every workspace starts with. The same six the product shipped with, so the
#: migration is a rename of the storage rather than a change of behaviour.
DEFAULT_STAGES = (
    ("new", 10, False, False),
    ("qualified", 30, False, False),
    ("proposal", 50, False, False),
    ("negotiation", 70, False, False),
    ("won", 100, True, True),
    ("lost", 0, False, True),
)


def _rows(db: Session, tenant_id: int) -> List[DealStage]:
    """The stage rows this workspace has. No seeding, so nothing recurses."""
    return (
        db.query(DealStage)
        .filter(DealStage.tenant_id == tenant_id)
        .order_by(DealStage.position, DealStage.id)
        .all()
    )


def seed_defaults(db: Session, tenant_id: int) -> List[DealStage]:
    """
    Give a workspace the six it starts with, if it has none.

    Called when a workspace is created. A workspace with no stages would make every
    board empty and every stage edit impossible, which is a state nobody can recover
    from inside the product. Flushed, not committed: the caller owns the transaction.
    """
    existing = _rows(db, tenant_id)
    if existing:
        return existing
    rows = [
        DealStage(
            tenant_id=tenant_id,
            name=name,
            position=position,
            probability=probability,
            is_won=is_won,
            is_closed=is_closed,
        )
        for position, (name, probability, is_won, is_closed) in enumerate(DEFAULT_STAGES)
    ]
    db.add_all(rows)
    db.flush()
    return rows


def stages_for(db: Session, tenant_id: int) -> List[DealStage]:
    """
    This workspace's board, left to right.

    A workspace that has no stage rows gets the six defaults here, because every
    caller of this function is asking "what can a deal be in" and the answer "none"
    is never usable. The migration seeded every workspace that existed and signup
    seeds every new one; this covers the paths that insert a tenant directly - a
    test fixture, a restore, a script.
    """
    return _rows(db, tenant_id) or seed_defaults(db, tenant_id)


def stages_by_id(db: Session, tenant_id: int) -> Dict[int, DealStage]:
    return {stage.id: stage for stage in stages_for(db, tenant_id)}


def stage_named(db: Session, tenant_id: int, name: str) -> Optional[DealStage]:
    """The stage a workspace calls this, matched the way a person types it."""
    wanted = (name or "").strip().lower()
    if not wanted:
        return None
    for stage in stages_for(db, tenant_id):
        if stage.name.strip().lower() == wanted:
            return stage
    return None


def default_stage(db: Session, tenant_id: int) -> Optional[DealStage]:
    """Where a new deal starts: the first stage on the board."""
    stages = stages_for(db, tenant_id)
    return stages[0] if stages else None


def closed_stage_ids(db: Session, tenant_id: int) -> set:
    return {stage.id for stage in stages_for(db, tenant_id) if stage.is_closed}


def won_stage_ids(db: Session, tenant_id: int) -> set:
    return {stage.id for stage in stages_for(db, tenant_id) if stage.is_won}


def is_closed(db: Session, tenant_id: int, stage_id: Optional[int]) -> bool:
    if stage_id is None:
        return False
    return stage_id in closed_stage_ids(db, tenant_id)
