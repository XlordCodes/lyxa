# app/services/report_builder.py
"""
Run a saved report, and refuse anything the registry does not declare.

Every report is validated against app/reports/datasets.py each time it runs, not
once when it was saved: a report saved before a column was removed is refused
with the column's name rather than failing halfway through a query.

The tenant filter is added by this module, never by the caller. A report with no
filters is a report over this workspace and nothing else - the row level security
policy is underneath as a second line, but a builder that relied on it alone
would be one misconfigured session away from answering with somebody else's rows.
"""

import csv
import io
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.core.errors import Refusal
from app.models.report import Report
from app.reports import datasets as registry

class ReportNotFound(Refusal):
    """No such report in this workspace. Its own error so the route can answer 404."""


#: How many rows a report answers with before it says there are more. A report
#: that tries to return a million rows is a download, not a report.
MAX_ROWS = 1000


class ReportService:
    def __init__(self, db: Session):
        self.db = db

    # -- writing ----------------------------------------------------------

    def create(
        self,
        tenant_id: int,
        *,
        name: str,
        dataset_key: str,
        columns: List[str],
        filters: Optional[List[dict]] = None,
        group_by: Optional[List[str]] = None,
        actor_id: Optional[int] = None,
    ) -> Report:
        """Save a report, after checking every name in it against the registry."""
        name = (name or "").strip()
        if not name:
            raise Refusal("Give the report a name.")
        cleaned = self.validate(dataset_key, columns, filters or [], group_by or [])

        existing = (
            self.db.query(Report).filter(Report.tenant_id == tenant_id, Report.name == name).first()
        )
        if existing is not None:
            raise Refusal(f"This workspace already has a report called {name}.")

        report = Report(
            tenant_id=tenant_id,
            name=name,
            dataset=dataset_key,
            columns=cleaned["columns"],
            filters=cleaned["filters"],
            group_by=cleaned["group_by"],
            created_by=actor_id,
        )
        self.db.add(report)
        self.db.commit()
        self.db.refresh(report)
        return report

    def validate(
        self, dataset_key: str, columns: List[str], filters: List[dict], group_by: List[str]
    ) -> Dict[str, list]:
        """
        Check every name in a report against the registry, and say which one failed.

        A refusal that names the column is the difference between "fix this" and
        "something about your report is wrong".
        """
        dataset = registry.dataset(dataset_key)
        if dataset is None:
            raise Refusal(
                f"There is no dataset called {dataset_key}. A report is built from: "
                + ", ".join(item.key for item in registry.all_datasets())
                + "."
            )
        if not columns:
            raise Refusal("Pick at least one column to show.")

        for key in columns:
            if dataset.column(key) is None:
                raise Refusal(f"{dataset.label} has no column called {key}.")
        for key in group_by:
            if dataset.column(key) is None:
                raise Refusal(f"{dataset.label} has no column called {key}, so it cannot be grouped by it.")
            if key not in columns:
                raise Refusal(f"Group by {key} means showing it too, so add it to the columns.")

        cleaned_filters = []
        for item in filters:
            key = (item or {}).get("column")
            column = dataset.column(key) if key else None
            if column is None:
                raise Refusal(f"{dataset.label} has no column called {key}, so it cannot be filtered on it.")
            op = (item or {}).get("op") or "eq"
            if op not in column.ops:
                raise Refusal(
                    f"{column.label} cannot be filtered with {op}. It takes: " + ", ".join(column.ops) + "."
                )
            value = (item or {}).get("value")
            if value is None or (isinstance(value, str) and not value.strip()):
                raise Refusal(f"The filter on {column.label} has no value.")
            if op == "between" and not (isinstance(value, list) and len(value) == 2):
                raise Refusal(f"The filter on {column.label} needs two values: a start and an end.")
            cleaned_filters.append({"column": key, "op": op, "value": value})

        return {"columns": list(columns), "filters": cleaned_filters, "group_by": list(group_by)}

    def delete(self, tenant_id: int, report_id: int) -> None:
        """Remove a report. Another workspace's id answers like one that never existed."""
        report = (
            self.db.query(Report)
            .filter(Report.id == report_id, Report.tenant_id == tenant_id)
            .first()
        )
        if report is None:
            raise ReportNotFound("No such report in this workspace.")
        self.db.delete(report)
        self.db.commit()

    def get(self, tenant_id: int, report_id: int) -> Report:
        """One report of this workspace, or a refusal that reads like a 404."""
        report = (
            self.db.query(Report)
            .filter(Report.id == report_id, Report.tenant_id == tenant_id)
            .first()
        )
        if report is None:
            raise ReportNotFound("No such report in this workspace.")
        return report

    def list(self, tenant_id: int) -> List[Report]:
        """Every report this workspace has saved, newest first."""
        return (
            self.db.query(Report)
            .filter(Report.tenant_id == tenant_id)
            .order_by(Report.created_at.desc())
            .all()
        )

    # -- running ----------------------------------------------------------

    def run(self, tenant_id: int, report: Report) -> Tuple[List[str], List[List], bool]:
        """
        The report's rows, the header, and whether there were more than the cap.

        The columns and filters are re-validated here, so a report saved against
        a column that has since gone is refused with that column's name.
        """
        cleaned = self.validate(report.dataset, report.columns, report.filters or [], report.group_by or [])
        dataset = registry.dataset(report.dataset)

        attributes = [getattr(dataset.model, dataset.column(key).attribute) for key in cleaned["columns"]]
        grouped = bool(cleaned["group_by"])

        if grouped:
            group_attributes = [
                getattr(dataset.model, dataset.column(key).attribute) for key in cleaned["group_by"]
            ]
            selected = list(group_attributes)
            header = list(cleaned["group_by"])
            for key in cleaned["columns"]:
                column = dataset.column(key)
                if key in cleaned["group_by"]:
                    continue
                if column.kind in ("number", "currency"):
                    selected.append(func.sum(getattr(dataset.model, column.attribute)))
                    header.append(f"sum_{key}")
            selected.append(func.count())
            header.append("count")
        else:
            selected = attributes
            header = list(cleaned["columns"])

        query = select(*selected).where(dataset.model.tenant_id == tenant_id)
        for item in cleaned["filters"]:
            column = dataset.column(item["column"])
            attribute = getattr(dataset.model, column.attribute)
            op, value = item["op"], item["value"]
            if op == "eq":
                query = query.where(attribute == self._typed(value, column.kind))
            elif op == "in":
                values = value if isinstance(value, list) else [value]
                query = query.where(attribute.in_([self._typed(item_value, column.kind) for item_value in values]))
            elif op == "between":
                start, end = value
                query = query.where(
                    and_(
                        attribute >= self._typed(start, column.kind),
                        attribute <= self._typed(end, column.kind),
                    )
                )
            elif op == "contains":
                query = query.where(attribute.ilike(f"%{value}%"))

        if grouped:
            query = query.group_by(*[getattr(dataset.model, dataset.column(key).attribute) for key in cleaned["group_by"]])
            query = query.order_by(func.count().desc())

        query = query.limit(MAX_ROWS + 1)
        rows = self.db.execute(query).all()
        truncated = len(rows) > MAX_ROWS
        rows = rows[:MAX_ROWS]

        return header, [list(row) for row in rows], truncated

    @staticmethod
    def _typed(value, kind: str):
        """A filter value as the column's own type, so a date is compared as a date."""
        if value is None:
            return None
        if kind == "number":
            return int(value)
        if kind == "currency":
            return Decimal(str(value))
        if kind == "date":
            if isinstance(value, datetime):
                return value
            if isinstance(value, date):
                return datetime.combine(value, datetime.min.time(), tzinfo=timezone.utc)
            text = str(value)
            if len(text) == 10:
                return datetime.combine(date.fromisoformat(text), datetime.min.time(), tzinfo=timezone.utc)
            return datetime.fromisoformat(text)
        return str(value)

    def as_csv(self, tenant_id: int, report: Report) -> str:
        """The report as CSV, with the header the run answered."""
        header, rows, _ = self.run(tenant_id, report)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(header)
        for row in rows:
            writer.writerow(["" if value is None else value for value in row])
        return buffer.getvalue()
