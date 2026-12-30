# app/api/reports.py
"""
Saved reports: pick a dataset, the columns, the filters and the grouping.

What this replaces: five hand-written answers (dashboard KPIs, sales summary, GST
summary, receivables, quote conversion). A workspace that wants "deals won by
seller by month" had no way to ask. This is a saved definition over a closed
registry of datasets and columns - never a query surface over every model.
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.permissions import require_member, require_viewer
from app.database import get_db
from app.models.auth import User
from app.reports import datasets as registry
from app.schemas.reports import (
    ColumnOut,
    DatasetOut,
    ReportIn,
    ReportOut,
    ReportRunOut,
)
from app.services.report_builder import ReportNotFound, ReportService

router = APIRouter()


def _out(report) -> ReportOut:
    return ReportOut(
        id=report.id,
        name=report.name,
        dataset=report.dataset,
        columns=list(report.columns or []),
        filters=list(report.filters or []),
        group_by=list(report.group_by or []),
        created_at=report.created_at,
    )


@router.get("/reports/datasets", response_model=List[DatasetOut])
def list_datasets(current_user: User = Depends(require_viewer())):
    """Every dataset a report may be built over, with the columns each one offers."""
    return [
        DatasetOut(
            key=dataset.key,
            label=dataset.label,
            columns=[
                ColumnOut(key=column.key, label=column.label, kind=column.kind, ops=column.ops)
                for column in dataset.columns
            ],
        )
        for dataset in registry.all_datasets()
    ]


@router.get("/reports", response_model=List[ReportOut])
def list_reports(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """Every report this workspace has saved, newest first."""
    return [_out(report) for report in ReportService(db).list(current_user.tenant_id)]


@router.post("/reports", response_model=ReportOut, status_code=status.HTTP_201_CREATED)
def create_report(
    payload: ReportIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Save a report. Every name in it is checked against the registry first."""
    service = ReportService(db)
    try:
        report = service.create(
            current_user.tenant_id,
            name=payload.name,
            dataset_key=payload.dataset,
            columns=payload.columns,
            filters=[item.model_dump() for item in payload.filters],
            group_by=payload.group_by,
            actor_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _out(report)


@router.delete("/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_member()),
):
    """Remove a report. Another workspace's id answers like one that never existed."""
    try:
        ReportService(db).delete(current_user.tenant_id, report_id)
    except ReportNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/reports/{report_id}/rows", response_model=ReportRunOut)
def run_report(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """
    The report's rows.

    A GET, because running a saved report reads and writes nothing: the role
    matrix treats a POST as a change, and a viewer may read. The definition is
    validated again here, so a report saved before a column was removed is
    refused with that column's name rather than failing halfway.
    """
    service = ReportService(db)
    try:
        report = service.get(current_user.tenant_id, report_id)
        header, rows, truncated = service.run(current_user.tenant_id, report)
    except ReportNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return ReportRunOut(header=header, rows=rows, truncated=truncated)


@router.get("/reports/{report_id}/export")
def export_report(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_viewer()),
):
    """The report as a CSV file."""
    service = ReportService(db)
    try:
        report = service.get(current_user.tenant_id, report_id)
        body = service.as_csv(current_user.tenant_id, report)
    except ReportNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    safe = "".join(character for character in report.name if character.isalnum() or character in " -_").strip()
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{safe or "report"}.csv"'},
    )
