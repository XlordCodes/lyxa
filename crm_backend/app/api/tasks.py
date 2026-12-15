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

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.schemas.task import TaskCreate, TaskOut, TaskUpdate
from app.services.task_service import TaskService

router = APIRouter()


def get_service(db: Session = Depends(get_db)) -> TaskService:
    return TaskService(db)


@router.get("", response_model=List[TaskOut])
def list_tasks(
    owner_id: Optional[int] = Query(None, description="Whose tasks. Omit for the whole workspace."),
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(open|done|cancelled)$"),
    record: Optional[str] = Query(None, description="contact, deal, lead or conversation"),
    record_id: Optional[int] = Query(None),
    due_before: Optional[datetime] = Query(None),
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_viewer()),
):
    return service.list(
        current_user.tenant_id,
        owner_id=owner_id,
        status_filter=status_filter,
        record=record,
        record_id=record_id,
        due_before=due_before,
    )


@router.get("/{task_id}", response_model=TaskOut)
def read_task(
    task_id: int,
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_viewer()),
):
    return service.get(current_user.tenant_id, task_id)


@router.post("", response_model=TaskOut, status_code=201)
def create_task(
    payload: TaskCreate,
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    return service.create(current_user.tenant_id, current_user, payload)


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    return service.update(current_user.tenant_id, task_id, current_user, payload)


@router.post("/{task_id}/complete", response_model=TaskOut)
def complete_task(
    task_id: int,
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    return service.close(current_user.tenant_id, task_id, current_user)


@router.post("/{task_id}/cancel", response_model=TaskOut)
def cancel_task(
    task_id: int,
    service: TaskService = Depends(get_service),
    current_user: User = Depends(require_member()),
):
    return service.close(current_user.tenant_id, task_id, current_user, cancelled=True)
