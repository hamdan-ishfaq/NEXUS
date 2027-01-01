"""
Analytics Router
GET /api/analytics/{business_id}
Returns aggregated stats for the analytics dashboard.
All from existing items table — no new tables needed.
"""
from __future__ import annotations
import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from src.auth import get_business_access
from src.db import AsyncSessionLocal, Business

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/{business_id}")
async def get_analytics(business: Business = Depends(get_business_access)):
    business_id = str(business.id)
    async with AsyncSessionLocal() as session:
        try:
            # Overall stats
            overall = await session.execute(text("""
                SELECT
                    COUNT(*)                                              AS total,
                    COUNT(*) FILTER (WHERE status::text = 'AUTO_HANDLED') AS auto_handled,
                    COUNT(*) FILTER (WHERE status::text = 'PENDING_HUMAN') AS pending_human,
                    ROUND(AVG(quality_score)::numeric, 3)                AS avg_quality
                FROM items
                WHERE business_id = :bid
            """), {"bid": business_id})
            row = overall.fetchone()

            # By category
            cats = await session.execute(text("""
                SELECT
                    LOWER(category::text)                                     AS category,
                    COUNT(*)                                                   AS total,
                    COUNT(*) FILTER (WHERE status::text = 'AUTO_HANDLED')     AS auto,
                    COUNT(*) FILTER (WHERE status::text = 'PENDING_HUMAN')    AS review,
                    ROUND(AVG(quality_score)::numeric, 3)                     AS avg_quality
                FROM items
                WHERE business_id = :bid AND category IS NOT NULL
                GROUP BY category
                ORDER BY total DESC
            """), {"bid": business_id})

            by_category = {}
            for c in cats.fetchall():
                by_category[c.category] = {
                    "total":       c.total,
                    "auto":        c.auto,
                    "review":      c.review,
                    "avg_quality": float(c.avg_quality or 0),
                }

            # Daily volume — last 14 days
            vol = await session.execute(text("""
                SELECT
                    DATE(created_at)                                           AS date,
                    COUNT(*)                                                   AS total,
                    COUNT(*) FILTER (WHERE status::text = 'AUTO_HANDLED')     AS auto,
                    COUNT(*) FILTER (WHERE status::text = 'PENDING_HUMAN')    AS review
                FROM items
                WHERE business_id = :bid
                  AND created_at >= NOW() - INTERVAL '14 days'
                GROUP BY DATE(created_at)
                ORDER BY date ASC
            """), {"bid": business_id})

            daily_volume = [
                {
                    "date":   str(v.date),
                    "total":  v.total,
                    "auto":   v.auto,
                    "review": v.review,
                }
                for v in vol.fetchall()
            ]

            # Urgency distribution
            urg = await session.execute(text("""
                SELECT urgency, COUNT(*) AS total
                FROM items
                WHERE business_id = :bid AND urgency IS NOT NULL
                GROUP BY urgency
                ORDER BY urgency
            """), {"bid": business_id})

            urgency_dist = [
                {"urgency": u.urgency, "total": u.total}
                for u in urg.fetchall()
            ]

            return {
                "total":          row.total or 0,
                "auto_handled":   row.auto_handled or 0,
                "pending_human":  row.pending_human or 0,
                "avg_quality":    float(row.avg_quality or 0),
                "by_category":    by_category,
                "daily_volume":   daily_volume,
                "urgency_dist":   urgency_dist,
            }

        except Exception as e:
            logger.error(f"[ANALYTICS] {e}")
            raise HTTPException(status_code=500, detail="Could not load analytics")
