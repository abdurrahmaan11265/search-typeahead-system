from __future__ import annotations

from fastapi import APIRouter

from app.core import metrics

router = APIRouter()


@router.get("/metrics")
async def get_metrics():
    """Performance counters for the report: cache hit rate, DB read/write counts,
    batch write-reduction ratio, and suggest-path latency percentiles."""
    return metrics.counters.snapshot()
