# app/services/saved_views.py
"""
Module: Saved Views
Context: The list screens

What a saved view may hold, and what happens when it is saved.

The vocabulary is not invented here: every key below is an argument the list
endpoint on that screen already takes, and nothing else is allowed in. A view
that stored a filter the screen cannot apply would look saved and then show
every row, which is worse than refusing to save it.

Validation is done once, on the way in, so a stored view can always be applied.
The screen and the API read the same table (VOCABULARY) for what is allowed, so
they cannot disagree about what a view is.
"""

import logging
from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.saved_view import SavedView

logger = logging.getLogger(__name__)

#: Every filter a view may store, per screen, with the type it must have. These
#: are the list endpoints' own query parameters: /leads takes statuses, owner_id,
#: created_after and q; /deals takes q, lead_id and contact_id; /contacts takes
#: q, sort and order.
VOCABULARY: Dict[str, Dict[str, str]] = {
    "leads": {
        "statuses": "text_list",
        "owner_id": "id",
        "created_after": "date",
        "q": "text",
    },
    "deals": {
        "q": "text",
        "lead_id": "id",
        "contact_id": "id",
    },
    "contacts": {
        "q": "text",
        "sort": "text",
        "order": "text",
    },
}

#: The three screens a view can belong to.
ENTITIES = tuple(VOCABULARY)

#: How much a name and a filter set may hold. A view is a sentence, not a report.
MAX_NAME = 80
MAX_KEYS = 8
MAX_TEXT = 200
MAX_LIST = 10


class SavedViewError(ValueError):
    """The view cannot be saved as asked, and the message says why."""


class SavedViewNotFound(LookupError):
    """No such view in this workspace."""


def _clean_text(value: Any, key: str) -> str:
    if not isinstance(value, str):
        raise SavedViewError(f"{key} must be text.")
    value = value.strip()
    if len(value) > MAX_TEXT:
        raise SavedViewError(f"{key} is longer than {MAX_TEXT} characters.")
    return value


def _clean(value: Any, kind: str, key: str) -> Any:
    if kind == "text":
        return _clean_text(value, key)
    if kind == "id":
        # An id is a positive whole number. Zero and negatives are not ids, and
        # a string that looks like one is a mistake on the screen, not a filter.
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise SavedViewError(f"{key} must be a whole number greater than zero.")
        return value
    if kind == "date":
        if not isinstance(value, str):
            raise SavedViewError(f"{key} must be a date, as YYYY-MM-DD.")
        try:
            date.fromisoformat(value)
        except ValueError:
            raise SavedViewError(f"{key} must be a date, as YYYY-MM-DD.")
        return value
    if kind == "text_list":
        if not isinstance(value, list) or not value:
            raise SavedViewError(f"{key} must be a list of at least one value.")
        if len(value) > MAX_LIST:
            raise SavedViewError(f"{key} holds more than {MAX_LIST} values.")
        return [_clean_text(item, key) for item in value]
    raise SavedViewError(f"{key} is not a filter this screen knows.")


def clean_filters(entity: str, filters: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The filters a screen may store, or a sentence saying what is wrong."""
    if entity not in VOCABULARY:
        raise SavedViewError(
            "A view belongs to one of: " + ", ".join(ENTITIES) + "."
        )
    if filters is None:
        return {}
    if not isinstance(filters, dict):
        raise SavedViewError("Filters must be a set of named values.")
    allowed = VOCABULARY[entity]
    unknown = sorted(set(filters) - set(allowed))
    if unknown:
        raise SavedViewError(
            f"{', '.join(unknown)} is not a filter the {entity} screen has."
        )
    if len(filters) > MAX_KEYS:
        raise SavedViewError(f"A view holds at most {MAX_KEYS} filters.")
    cleaned = {}
    for key, value in filters.items():
        # An empty value is not a filter: it is the absence of one, and storing
        # it would make the view look narrower than it is.
        if value is None or value == "" or value == []:
            continue
        cleaned[key] = _clean(value, allowed[key], key)
    return cleaned


def clean_name(name: str) -> str:
    """The name a view may hold: present, and at most MAX_NAME characters."""
    name = (name or "").strip()
    if not name:
        raise SavedViewError("A view needs a name.")
    if len(name) > MAX_NAME:
        raise SavedViewError(f"A name is at most {MAX_NAME} characters.")
    return name


class SavedViewService:
    def __init__(self, db: Session):
        """One service per request, on this session."""
        self.db = db

    def list(self, tenant_id: int, entity: Optional[str] = None) -> List[SavedView]:
        """The workspace's views by name, optionally only one screen's."""
        query = self.db.query(SavedView).filter(SavedView.tenant_id == tenant_id)
        if entity:
            if entity not in VOCABULARY:
                raise SavedViewError(
                    "A view belongs to one of: " + ", ".join(ENTITIES) + "."
                )
            query = query.filter(SavedView.entity == entity)
        return query.order_by(SavedView.name.asc()).all()

    def get(self, tenant_id: int, view_id: int) -> SavedView:
        """The view, or a 404 scoped to the workspace."""
        row = (
            self.db.query(SavedView)
            .filter(SavedView.tenant_id == tenant_id, SavedView.id == view_id)
            .first()
        )
        if row is None:
            raise SavedViewNotFound("No such view in this workspace.")
        return row

    def create(
        self,
        tenant_id: int,
        entity: str,
        name: str,
        filters: Optional[Dict[str, Any]],
        user_id: Optional[int],
    ) -> SavedView:
        """
        Save a view once its name and filters pass the screen's vocabulary.

        A name already used on that screen is refused: two views with one name
        is a list nobody can pick from.
        """
        row = SavedView(
            tenant_id=tenant_id,
            entity=entity,
            name=clean_name(name),
            filters=clean_filters(entity, filters),
            created_by=user_id,
        )
        self.db.add(row)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise SavedViewError(f"There is already a view called {row.name} on this screen.")
        self.db.refresh(row)
        return row

    def update(
        self,
        tenant_id: int,
        view_id: int,
        name: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
    ) -> SavedView:
        """Change the name, the filters, or both, re-checked against the view's own screen."""
        row = self.get(tenant_id, view_id)
        if name is not None:
            row.name = clean_name(name)
        if filters is not None:
            row.filters = clean_filters(row.entity, filters)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise SavedViewError(f"There is already a view called {row.name} on this screen.")
        self.db.refresh(row)
        return row

    def delete(self, tenant_id: int, view_id: int) -> None:
        """Delete the view. Nothing it was filtering is touched."""
        row = self.get(tenant_id, view_id)
        self.db.delete(row)
        self.db.commit()
