# app/api/custom_fields.py
"""
The fields a workspace says its contacts and companies carry.

Reading them is any role's: a form needs to know which fields exist to show them.
Defining one is a member's, because a field is a change to the shape every record
of that type will carry. A value is checked against its definition before it is
stored, and a refused value names the field and the reason.

Nothing here deletes a value: removing a definition soft-deletes it, and the
values under it stay on the records that already carry them.
"""
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.authentication.deps import get_current_user
from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.models.company import Company
from app.models.crm import Contact
from app.models.custom_field import CustomFieldDefinition
from app.services import custom_fields as service

router = APIRouter()

#: A key is an identifier: lower-case letters, digits and underscores.
KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

#: The record type each route prefix means, so the value routes know what to check.
ENTITY_FOR_PREFIX = {"contacts": "contact", "companies": "company"}


class DefinitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entity: str
    key: str
    label: str
    field_type: str
    options: Optional[List[str]] = None
    required: bool
    position: int


class DefinitionIn(BaseModel):
    entity: str = Field(..., pattern="^(contact|company)$")
    key: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=120)
    field_type: str = Field(..., pattern="^(text|number|date|boolean|select)$")
    options: Optional[List[str]] = None
    required: bool = False
    position: int = 0


class ValuesIn(BaseModel):
    values: Dict[str, Any]


class ValuesOut(BaseModel):
    id: int
    custom_fields: Dict[str, Any]


class DefinitionDeleted(BaseModel):
    status: str


def _live(db: Session, tenant_id: int):
    return db.query(CustomFieldDefinition).filter(
        CustomFieldDefinition.tenant_id == tenant_id,
        CustomFieldDefinition.deleted_at.is_(None),
    )


@router.get("", response_model=List[DefinitionOut])
def list_definitions(
    entity: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """Every live field this workspace defined, in the order a form shows them."""
    query = _live(db, current_user.tenant_id)
    if entity is not None:
        if entity not in service.ENTITIES:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unknown record type")
        query = query.filter(CustomFieldDefinition.entity == entity)
    return query.order_by(CustomFieldDefinition.position, CustomFieldDefinition.id).all()


@router.post("", response_model=DefinitionOut, status_code=status.HTTP_201_CREATED)
def create_definition(
    payload: DefinitionIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """
    Define a field.

    A key is an identifier, so it is checked as one; a select with no choices
    would accept nothing, so it is refused; and a key already in use in this
    workspace is a conflict rather than a second field with the same name.
    """
    key = payload.key.strip().lower()
    if not KEY_PATTERN.match(key):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A key is lower-case letters, digits and underscores, and starts with a letter.",
        )
    if payload.field_type == "select" and not payload.options:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A select field needs at least one choice.",
        )
    existing = (
        _live(db, current_user.tenant_id)
        .filter(
            CustomFieldDefinition.entity == payload.entity,
            CustomFieldDefinition.key == key,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This workspace already has a field with that key.",
        )

    definition = CustomFieldDefinition(
        tenant_id=current_user.tenant_id,
        entity=payload.entity,
        key=key,
        label=payload.label.strip(),
        field_type=payload.field_type,
        options=payload.options if payload.field_type == "select" else None,
        required=payload.required,
        position=payload.position,
    )
    db.add(definition)
    db.commit()
    db.refresh(definition)
    return definition


@router.delete("/{definition_id}", response_model=DefinitionDeleted)
def delete_definition(
    definition_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Stop offering a field. The values already recorded under it stay recorded."""
    definition = _live(db, current_user.tenant_id).filter(
        CustomFieldDefinition.id == definition_id
    ).first()
    if definition is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Field not found")
    definition.deleted_at = datetime.now(timezone.utc)
    db.add(definition)
    db.commit()
    return DefinitionDeleted(status="deleted")


def _record(db: Session, tenant_id: int, entity: str, record_id: int):
    model = Contact if entity == "contact" else Company
    return (
        db.query(model)
        .filter(
            model.id == record_id,
            model.tenant_id == tenant_id,
            model.deleted_at.is_(None),
        )
        .first()
    )


def _set_values(db: Session, tenant_id: int, entity: str, record_id: int, values: Dict[str, Any]) -> ValuesOut:
    """
    Check a payload against the definitions and merge it into the record.

    An unknown record type answers exactly like a record that is not there: the
    difference would tell a stranger which ids are real, and a route that names an
    id has no business saying more than "not found".
    """
    record = None if entity not in service.ENTITIES else _record(db, tenant_id, entity, record_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Record not found")

    try:
        service.apply(db, tenant_id, entity, record, values)
    except service.FieldRefused as refused:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{refused.field}: {refused.reason}",
        )
    db.add(record)
    db.commit()
    db.refresh(record)
    return ValuesOut(id=record.id, custom_fields=record.custom_fields or {})


@router.put("/values/contact/{record_id}", response_model=ValuesOut)
def set_contact_values(
    record_id: int,
    payload: ValuesIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Set some of a contact's custom values, checked against the definitions."""
    return _set_values(db, current_user.tenant_id, "contact", record_id, payload.values)


@router.put("/values/company/{record_id}", response_model=ValuesOut)
def set_company_values(
    record_id: int,
    payload: ValuesIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Set some of a company's custom values, checked against the definitions."""
    return _set_values(db, current_user.tenant_id, "company", record_id, payload.values)
