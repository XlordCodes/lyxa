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

    Reads only. It used to seed a workspace with none, which meant a read could
    write - and under row level security a session reading another workspace's
    board was refused mid-read, which is the right refusal for the wrong reason.
    Seeding belongs where a workspace is created: signup, the migration, and the
    connection that inserts a deal into a board that has none.
    """
    return _rows(db, tenant_id)


def stages_by_id(db: Session, tenant_id: int) -> Dict[int, DealStage]:
    """This workspace's stages, keyed by id, for a caller holding deal rows."""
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
    """The ids of the stages a deal stops changing in, won and lost included."""
    return {stage.id for stage in stages_for(db, tenant_id) if stage.is_closed}


def won_stage_ids(db: Session, tenant_id: int) -> set:
    """The ids of the stages this workspace counts as revenue."""
    return {stage.id for stage in stages_for(db, tenant_id) if stage.is_won}


def is_closed(db: Session, tenant_id: int, stage_id: Optional[int]) -> bool:
    """Whether this workspace's stage ends a deal. False for an id it does not have."""
    if stage_id is None:
        return False
    return stage_id in closed_stage_ids(db, tenant_id)


# ---------------------------------------------------------------------------
# Changing the board
# ---------------------------------------------------------------------------

def create_stage(db: Session, tenant_id: int, name: str, position: Optional[int] = None,
                 probability: Optional[int] = None, is_won: bool = False,
                 is_closed: bool = False) -> DealStage:
    """Add a column to this workspace's board."""
    from app.core.errors import Refusal

    clean = (name or "").strip()
    if not clean:
        raise Refusal("A stage needs a name.")
    if stage_named(db, tenant_id, clean) is not None:
        raise Refusal(f"This workspace already has a stage called '{clean}'.")
    if is_won:
        is_closed = True  # a won stage is a closed one; the check constraint says so
    rows = _rows(db, tenant_id)
    if position is None:
        position = (rows[-1].position + 10) if rows else 0
    stage = DealStage(
        tenant_id=tenant_id,
        name=clean,
        position=position,
        probability=probability,
        is_won=is_won,
        is_closed=is_closed,
    )
    db.add(stage)
    db.flush()
    return stage


def update_stage(db: Session, tenant_id: int, stage_id: int, **fields) -> DealStage:
    """
    Rename, reorder, or change what a stage means.

    A rename is safe because deals point at the row, not at the word: the whole
    point of the change. Closing is not something a stage holding deals can undo,
    because a deal in an open stage that stops being open is a deal that ended
    without anybody saying so.
    """
    from app.core.errors import Refusal

    stage = (
        db.query(DealStage)
        .filter(DealStage.id == stage_id, DealStage.tenant_id == tenant_id)
        .first()
    )
    if stage is None:
        # 404, not 400: the stage is not in this workspace, which is the same
        # answer as an id that never existed. A different code for a real id would
        # tell a stranger which ids are real.
        raise Refusal(f"No stage with id {stage_id} in this workspace.", status_code=404)

    name = fields.get("name")
    if name is not None:
        clean = name.strip()
        if not clean:
            raise Refusal("A stage needs a name.")
        clash = stage_named(db, tenant_id, clean)
        if clash is not None and clash.id != stage.id:
            raise Refusal(f"This workspace already has a stage called '{clean}'.")
        stage.name = clean
    if fields.get("position") is not None:
        stage.position = int(fields["position"])
    if fields.get("probability") is not None:
        stage.probability = int(fields["probability"])
    if fields.get("is_won") is not None:
        stage.is_won = bool(fields["is_won"])
        if stage.is_won:
            stage.is_closed = True
    if fields.get("is_closed") is not None:
        wanted = bool(fields["is_closed"])
        if not wanted and stage.is_won:
            raise Refusal("A won stage is a closed one, so this one cannot open again.")
        stage.is_closed = wanted
    db.flush()
    return stage


def delete_stage(db: Session, tenant_id: int, stage_id: int) -> None:
    """
    Take a column off the board, if no deal is standing in it.

    A stage holding deals is refused and the refusal names how many: moving those
    deals somewhere else is a decision about those deals, and this is not the
    place to make it quietly.
    """
    from app.core.errors import Refusal
    from app.models.crm import Deal

    stage = (
        db.query(DealStage)
        .filter(DealStage.id == stage_id, DealStage.tenant_id == tenant_id)
        .first()
    )
    if stage is None:
        # 404, not 400: the stage is not in this workspace, which is the same
        # answer as an id that never existed. A different code for a real id would
        # tell a stranger which ids are real.
        raise Refusal(f"No stage with id {stage_id} in this workspace.", status_code=404)
    holding = (
        db.query(Deal).filter(Deal.tenant_id == tenant_id, Deal.stage_id == stage.id).count()
    )
    if holding:
        raise Refusal(
            f"{holding} deal{'s' if holding != 1 else ''} {'are' if holding != 1 else 'is'} in "
            f"'{stage.name}', so it cannot be removed. Move "
            f"{'them' if holding != 1 else 'it'} to another stage first.",
            status_code=409,
        )
    remaining = [row for row in _rows(db, tenant_id) if row.id != stage.id]
    if not remaining:
        raise Refusal(
            "This is the only stage this workspace has, so removing it would leave "
            "nowhere for a deal to go.",
            status_code=409,
        )
    db.delete(stage)
    db.flush()
