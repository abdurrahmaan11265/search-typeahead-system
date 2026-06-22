from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/trending")
async def trending(request: Request):
    """Current recency-aware trending searches (falls back to all-time popular when
    there is no recent activity)."""
    state = request.app.state.app
    return {"trending": state.trending.get_trending()}
