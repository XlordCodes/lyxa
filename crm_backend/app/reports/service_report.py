# app/reports/service_report.py
"""
Module: Analytics Reporting Service
Context: Pod C - Module 7 (Analytics).

Provides read-only access to aggregated data for dashboards.
Uses raw SQL queries for efficiency over large datasets.

Every query here is scoped to a tenant. The tenant id is a required argument so
a caller cannot accidentally read platform-wide numbers.
"""

import logging
from typing import Dict, List, Any
from sqlalchemy.orm import Session
from sqlalchemy import text

logger = logging.getLogger(__name__)

class ReportService:
    def __init__(self, db: Session):
        self.db = db

    def get_kpi_counts(self, tenant_id: int) -> Dict[str, int]:
        """
        Calculates delivery KPIs (Sent vs Delivered vs Read vs Failed) for one
        tenant.

        bulk_messages has no tenant column of its own, so the scope comes
        through its parent job. Uses PostgreSQL's FILTER clause for a
        single-pass aggregation.
        """
        sql = text("""
            SELECT 
                COUNT(*) FILTER (WHERE m.status = 'sent') as sent,
                COUNT(*) FILTER (WHERE m.status = 'delivered') as delivered,
                COUNT(*) FILTER (WHERE m.status = 'read') as read,
                COUNT(*) FILTER (WHERE m.status = 'failed') as failed
            FROM bulk_messages m
            JOIN bulk_jobs j ON j.id = m.job_id
            WHERE j.tenant_id = :tenant_id
        """)
        
        result = self.db.execute(sql, {"tenant_id": tenant_id}).fetchone()
        
        if not result:
            return {"sent": 0, "delivered": 0, "read": 0, "failed": 0}
            
        # Convert SQLAlchemy Row to dictionary safely
        return dict(result._mapping)

    def get_sentiment_mix(self, tenant_id: int) -> List[Dict[str, Any]]:
        """
        Retrieves the sentiment distribution (e.g., 60% Positive, 10% Negative)
        for one tenant.
        
        Returns:
            List[Dict[str, Any]]: List of sentiment counts grouped by sentiment type.
        
        Raises:
            SQLAlchemyError: If the database query fails (bubbles up to caller).
        """
        sql = text("""
            SELECT sentiment, COUNT(*) as count 
            FROM chat_messages 
            WHERE sentiment IS NOT NULL 
              AND tenant_id = :tenant_id
            GROUP BY sentiment
        """)
        results = self.db.execute(sql, {"tenant_id": tenant_id}).fetchall()
        return [{"sentiment": row.sentiment, "count": row.count} for row in results]

    def get_avg_response_time(self, tenant_id: int) -> List[Dict[str, Any]]:
        """
        Retrieves average response time metrics for one tenant.
        Relies on a Materialized View ('v_avg_response') for performance; the
        view is keyed by conversation, so the tenant scope is joined in.
        
        Returns:
            List[Dict[str, Any]]: List of average response time records.
        
        Raises:
            SQLAlchemyError: If the database query fails (bubbles up to caller).
        """
        # We limit to 50 to prevent overloading the dashboard if the view is huge
        sql = text("""
            SELECT v.conversation_id, v.avg_response_seconds
            FROM v_avg_response v
            JOIN conversations c ON c.id = v.conversation_id
            WHERE c.tenant_id = :tenant_id
            LIMIT 50
        """)
        results = self.db.execute(sql, {"tenant_id": tenant_id}).fetchall()
        return [dict(row._mapping) for row in results]
