from __future__ import annotations

from fastapi import APIRouter, Query, Request

from app.core.config import settings

router = APIRouter()


@router.get("/suggest")
async def suggest(
    request: Request,
    q: str = Query("", description="prefix to autocomplete"),
    ranking: str = Query("basic", pattern="^(basic|recency)$"),
):
    """Top suggestions for a prefix, sorted by count (basic) or recency-aware (recency)."""
    state = request.app.state.app
    prefix = q.strip()
    if len(prefix) < settings.min_prefix_len:
        # Empty/too-short prefix -> surface trending instead of an empty list.
        return {
            "prefix": prefix,
            "ranking": ranking,
            "cache": "n/a",
            "node": None,
            "suggestions": state.trending.get_trending(),
            "trending": True,
        }
    return await state.suggestions.suggest(prefix, settings.suggest_limit, ranking)
