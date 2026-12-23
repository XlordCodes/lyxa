# app/services/task_service.py
"""
Tasks: writing one down, handing it over, and closing it.

Every rule that matters lives here rather than in the route, because the sweep
and the record pages use the same rules: a task belongs to one workspace, only
its owner or an admin may close or reassign it, and a closed task records when it
was closed. The routes are thin because the meaning is not in the HTTP layer.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.models.auth import User
from app.models.crm import Contact, Deal, Lead
from app.models.chat import Conversation
from app.models.task import Task
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)

#: The record a task can hang off, and the table that proves it exists.
RECORD_MODELS = {
    "contact": (Contact, "contact_id"),
    "deal": (Deal, "deal_id"),
    "lead": (Lead, "lead_id"),
    "conversation": (Conversation, "conversation_id"),
}


#: The order a task list is read in, as an explicit rank. The status column is a
#: word, so ordering by it sorts "cancelled" and "done" ahead of "open" - the
#: finished work sits on top of the work that is left.
STATUS_RANK = case(
    {"open": 0, "done": 1, "cancelled": 2},
    value=Task.status,
    else_=3,
)


class TaskService:
    def __init__(self, db: Session):
        self.db = db

    # --- reads -----------------------------------------------------------

    def _scoped(self):
        return self.db.query(Task)

    def get(self, tenant_id: int, task_id: int) -> Task:
        """The task, or a 404. Another workspace's id answers the same as a made-up one."""
        task = self._scoped().filter(Task.tenant_id == tenant_id, Task.id == task_id).first()
        if task is None:
            # 404 for another workspace's id and for a made-up one: the difference
            # is exactly what somebody probing ids would use.
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")
        return task

    def list(
        self,
        tenant_id: int,
        *,
        owner_id: Optional[int] = None,
        status_filter: Optional[str] = None,
        record: Optional[str] = None,
        record_id: Optional[int] = None,
        due_before: Optional[datetime] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Task]:
        """
        The workspace's tasks, open work first, then by when it is due.

        The status is ranked rather than sorted, because the column is a word:
        alphabetically "cancelled" and "done" come before "open", which puts the
        finished work on top of the work that is left.
        """
        query = self._scoped().filter(Task.tenant_id == tenant_id)
        if owner_id is not None:
            query = query.filter(Task.owner_id == owner_id)
        if status_filter is not None:
            query = query.filter(Task.status == status_filter)
        if record is not None:
            if record not in RECORD_MODELS:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"A task can hang off {', '.join(sorted(RECORD_MODELS))}.",
                )
            column = getattr(Task, RECORD_MODELS[record][1])
            query = query.filter(column == record_id)
        if due_before is not None:
            query = query.filter(Task.due_at.isnot(None), Task.due_at <= due_before)
        # Open work first, then done, then cancelled, then by when it is due and
        # finally by when it was written. The rank is explicit because the status
        # is a word: sorted alphabetically, "cancelled" comes before "done" and
        # both come before "open", so finished work led the list.
        return (
            query.order_by(
                STATUS_RANK,
                Task.due_at.asc().nullslast(),
                Task.created_at.desc(),
            )
            .offset(skip)
            .limit(limit)
            .all()
        )

    def count(
        self,
        tenant_id: int,
        *,
        owner_id: Optional[int] = None,
        status_filter: Optional[str] = None,
        record: Optional[str] = None,
        record_id: Optional[int] = None,
        due_before: Optional[datetime] = None,
    ) -> int:
        """How many tasks the same filters would return, for the list's total."""
        query = self.db.query(func.count(Task.id)).filter(Task.tenant_id == tenant_id)
        if owner_id is not None:
            query = query.filter(Task.owner_id == owner_id)
        if status_filter is not None:
            query = query.filter(Task.status == status_filter)
        if record is not None and record in RECORD_MODELS:
            query = query.filter(getattr(Task, RECORD_MODELS[record][1]) == record_id)
        if due_before is not None:
            query = query.filter(Task.due_at.isnot(None), Task.due_at <= due_before)
        return query.scalar() or 0

    # --- writes ----------------------------------------------------------

    def _user_in_workspace(self, tenant_id: int, user_id: int) -> User:
        user = (
            self.db.query(User)
            .filter(User.tenant_id == tenant_id, User.id == user_id)
            .first()
        )
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="That person is not in this workspace.",
            )
        return user

    def _check_record(self, tenant_id: int, record: str, record_id: Optional[int]) -> None:
        if record_id is None:
            return
        model = RECORD_MODELS[record][0]
        exists = (
            self.db.query(model.id)
            .filter(model.tenant_id == tenant_id, model.id == record_id)
            .first()
        )
        if exists is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No such {record} in this workspace.",
            )

    def create(self, tenant_id: int, actor: User, payload) -> Task:
        """
        Write a task, owned by the caller unless the body names somebody else.

        The owner and every record the task hangs off are checked against this
        workspace first, so a task cannot be assigned to, or attached to, a row
        that belongs to somebody else.
        """
        owner_id = payload.owner_id or actor.id
        self._user_in_workspace(tenant_id, owner_id)
        for record, (_, column) in RECORD_MODELS.items():
            self._check_record(tenant_id, record, getattr(payload, column))

        task = Task(
            tenant_id=tenant_id,
            owner_id=owner_id,
            created_by=actor.id,
            title=payload.title,
            notes=payload.notes,
            due_at=payload.due_at,
            status="open",
            contact_id=payload.contact_id,
            deal_id=payload.deal_id,
            lead_id=payload.lead_id,
            conversation_id=payload.conversation_id,
        )
        self.db.add(task)
        self.db.flush()
        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Task",
            entity_id=task.id,
            action="create",
            changes={"title": task.title, "owner_id": task.owner_id, "due_at": str(task.due_at)},
            tenant_id=tenant_id,
        )
        self.db.commit()
        self.db.refresh(task)
        return task

    def _may_change(self, task: Task, actor: User) -> bool:
        return task.owner_id == actor.id or getattr(actor.role, "name", None) == "admin"

    def update(self, tenant_id: int, task_id: int, actor: User, payload) -> Task:
        """
        Change the fields that are present, and audit the ones that changed.

        Only the task's owner or an admin may change it, which is the rule the
        routes rely on rather than repeat.
        """
        task = self.get(tenant_id, task_id)
        if not self._may_change(task, actor):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the person this task belongs to, or an admin, can change it.",
            )
        changes = {}
        if payload.title is not None and payload.title != task.title:
            changes["title"] = {"old": task.title, "new": payload.title}
            task.title = payload.title
        if payload.notes is not None and payload.notes != task.notes:
            changes["notes"] = {"old": task.notes, "new": payload.notes}
            task.notes = payload.notes
        # An explicit null clears the date. "Omitted means unchanged" and "null
        # means no date" are different answers, and a reminder you cannot take
        # the date off is a reminder people stop writing.
        if "due_at" in payload.model_fields_set and payload.due_at != task.due_at:
            changes["due_at"] = {"old": str(task.due_at), "new": str(payload.due_at)}
            task.due_at = payload.due_at
        if payload.owner_id is not None and payload.owner_id != task.owner_id:
            self._user_in_workspace(tenant_id, payload.owner_id)
            changes["owner_id"] = {"old": task.owner_id, "new": payload.owner_id}
            task.owner_id = payload.owner_id
        if changes:
            AuditService(self.db).log_event(
                actor_id=actor.id,
                entity="Task",
                entity_id=task.id,
                action="update",
                changes=changes,
                tenant_id=tenant_id,
            )
        self.db.commit()
        self.db.refresh(task)
        return task

    def close(self, tenant_id: int, task_id: int, actor: User, *, cancelled: bool = False) -> Task:
        """
        Close the task as done, or as cancelled with ``cancelled`` set.

        Closing something already closed is refused rather than recorded twice:
        the second close would move the date the task was finished.
        """
        task = self.get(tenant_id, task_id)
        if not self._may_change(task, actor):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the person this task belongs to, or an admin, can close it.",
            )
        if task.status == "done":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="That task is already done."
            )
        if task.status == "cancelled":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="That task is already cancelled."
            )
        task.status = "cancelled" if cancelled else "done"
        task.completed_at = datetime.now(timezone.utc)
        AuditService(self.db).log_event(
            actor_id=actor.id,
            entity="Task",
            entity_id=task.id,
            action="cancel" if cancelled else "complete",
            changes={"status": task.status},
            tenant_id=tenant_id,
        )
        self.db.commit()
        self.db.refresh(task)
        return task
