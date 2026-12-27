# app/services/custom_fields.py
"""
Module: Custom Fields
Context: What a workspace's field definitions say a value must be.

The values live in the record's own `custom_fields` JSON column, because that is
what the lists, the exports and the segment builder already read. This module is
the other half: it checks a value against the definition before it is stored, and
it says which field was wrong when it refuses.

One resolver, one message. A refused value names the field and the reason in the
same sentence, because "invalid value" leaves somebody comparing types by hand.
"""

from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.custom_field import CustomFieldDefinition

#: The types a definition may name. A closed list: the validator has a branch for
#: each one, and a type with no branch would accept anything.
FIELD_TYPES = ("text", "number", "date", "boolean", "select")

#: The record types a definition may belong to.
ENTITIES = ("contact", "company")


class FieldRefused(Exception):
    """A value that does not fit its definition, or a key that has none."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason


def definitions_for(
    db: Session, tenant_id: int, entity: str
) -> List[CustomFieldDefinition]:
    """The live definitions for one record type, in the order a form shows them."""
    return (
        db.query(CustomFieldDefinition)
        .filter(
            CustomFieldDefinition.tenant_id == tenant_id,
            CustomFieldDefinition.entity == entity,
            CustomFieldDefinition.deleted_at.is_(None),
        )
        .order_by(CustomFieldDefinition.position, CustomFieldDefinition.id)
        .all()
    )


def _check_type(definition: CustomFieldDefinition, value: Any) -> Any:
    """The value as it should be stored, or a FieldRefused saying why not."""
    label = definition.label or definition.key

    if value is None or value == "":
        if definition.required:
            raise FieldRefused(label, "this field is required")
        return None

    kind = definition.field_type

    if kind == "text":
        if not isinstance(value, str):
            raise FieldRefused(label, "this field holds text")
        return value

    if kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise FieldRefused(label, "this field holds a number")
        return value

    if kind == "boolean":
        if not isinstance(value, bool):
            raise FieldRefused(label, "this field is yes or no")
        return value

    if kind == "date":
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, str):
            try:
                return date.fromisoformat(value).isoformat()
            except ValueError:
                raise FieldRefused(label, "this field holds a date as YYYY-MM-DD")
        raise FieldRefused(label, "this field holds a date as YYYY-MM-DD")

    if kind == "select":
        choices = definition.options or []
        if value not in choices:
            raise FieldRefused(label, "that is not one of the choices for this field")
        return value

    # A definition whose type nobody taught this validator to check is refused
    # rather than stored: accepting it would be the one hole the types exist to close.
    raise FieldRefused(label, "this field's type cannot be checked")


def validate(
    db: Session, tenant_id: int, entity: str, values: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Check a whole payload against the workspace's definitions.

    Every value is checked before any is stored, so a payload with one bad field
    stores nothing: half a record is worse than a refusal that says which field.
    """
    definitions = {row.key: row for row in definitions_for(db, tenant_id, entity)}
    checked: Dict[str, Any] = {}
    for key, value in values.items():
        definition = definitions.get(key)
        if definition is None:
            raise FieldRefused(key, "this workspace has no such field")
        checked[key] = _check_type(definition, value)

    # A required field that the payload leaves out entirely is refused too: a
    # record cannot be saved without it just because nobody mentioned it.
    for key, definition in definitions.items():
        if definition.required and key not in checked:
            raise FieldRefused(definition.label or key, "this field is required")

    return checked


def apply(db: Session, tenant_id: int, entity: str, record, values: Dict[str, Any]):
    """
    Validate and merge into the record's own column.

    A merge rather than a replace: a partial update from a form that shows three
    fields must not delete the fourth somebody else filled in.
    """
    checked = validate(db, tenant_id, entity, values)
    merged = dict(record.custom_fields or {})
    merged.update({key: value for key, value in checked.items() if value is not None})
    for key, value in checked.items():
        if value is None:
            merged.pop(key, None)
    record.custom_fields = merged
    return record
