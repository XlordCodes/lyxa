# app/api/tasks.py
"""
What somebody has to do, and when.

Reads are open to every role in the workspace, because a viewer who cannot see
what is due cannot answer the customer asking about it. Writes are a member's,
and closing or reassigning a task is its owner's or an admin's - the service
enforces that, not the route.

Nothing here sends anything. The daily sweep reads this table and raises one
notification per task that has come due.
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.pagination import set_total
from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.schemas.task import TaskCreate, TaskOut, TaskUpdate
from app.services.task_service import TaskService

router = APIRouter()


def get_service(db: Session = Depends(get_db)) -> TaskService:
    """The service for this request, on the request's session."""
    return TaskService(db)


@router.get("", response_model=List[TaskOut])
def list_tasks(
    response: Response,
    owner_id: Optional[int] = Query(None, description="Whose tasks. Omit for the whole workspace."),
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(open|done|cancelled)$"),
    record: Optional[str] = Query(None, description="contact, deal, lead or conversation"),
    record_id: Optional[int] = Query(None),
    due_before: Optional[datetime] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_viewer()),
):
    """
    The workspace's tasks, in the order a person reads them.

    The order is the service's: open work first, then by when it is due, then by
    when it was written. The total is the count before the page, so a client can
    say "26-50 of 143" rather than "26-50 of 50".
    """
    set_total(
        response,
        service.count(
            current_user.tenant_id,
            owner_id=owner_id,
            status_filter=status_filter,
            record=record,
            record_id=record_id,
            due_before=due_before,
        ),
    )
    return service.list(
        current_user.tenant_id,
        owner_id=owner_id,
        status_filter=status_filter,
        record=record,
        record_id=record_id,
        due_before=due_before,
        skip=skip,
        limit=limit,
    )


@router.get("/{task_id}", response_model=TaskOut)
def read_task(
    task_id: int,
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_viewer()),
):
    """One task. Another workspace's id is answered as not found, by the service."""
    return service.get(current_user.tenant_id, task_id)


@router.post("", response_model=TaskOut, status_code=201)
def create_task(
    payload: TaskCreate,
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """Write a task. Who may be assigned one is the service's rule."""
    return service.create(current_user.tenant_id, current_user, payload)


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """Change the fields that are present. Who may reassign or close is the service's rule."""
    return service.update(current_user.tenant_id, task_id, current_user, payload)


@router.post("/{task_id}/complete", response_model=TaskOut)
def complete_task(
    task_id: int,
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """Close the task as done."""
    return service.close(current_user.tenant_id, task_id, current_user)


@router.post("/{task_id}/cancel", response_model=TaskOut)
def cancel_task(
    task_id: int,
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    """Close the task as cancelled: the same write with the other outcome."""
    return service.close(current_user.tenant_id, task_id, current_user, cancelled=True)
