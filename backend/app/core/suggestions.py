"""Suggestion service: the low-latency read path behind GET /suggest.

Read-through cache flow:
  1. Route the prefix to its owning Redis node via the consistent-hash ring.
  2. Cache HIT  -> return cached candidate list immediately.
     Cache MISS -> compute top-N candidates from Postgres, populate the node, return.
  3. Apply ranking:
       - "basic"   : already count-ordered, return first `limit`.
       - "recency" : blend each candidate's all-time count with its recent trending
                     score and return the top `limit`. Re-ranking happens at read time
                     ON TOP of the cached candidates, so recency changes never require
                     invalidating the prefix cache.
"""
from __future__ import annotations

import time

from app.core import metrics
from app.core.cache import DistributedCache
from app.core.config import settings
from app.core.trending import TrendingEngine


class SuggestionService:
    def __init__(self, repo, cache: DistributedCache, trending: TrendingEngine):
        self.repo = repo
        self.cache = cache
        self.trending = trending

    async def _candidates(self, prefix: str) -> dict:
        """Return cached/computed candidate list plus routing + hit/miss info."""
        node = self.cache.node_for(prefix)
        cached = await self.cache.get(prefix)
        if cached is not None:
            metrics.counters.cache_hits += 1
            return {"candidates": cached, "node": node, "cache": "hit"}

        metrics.counters.cache_misses += 1
        candidates = await self.repo.top_k_for_prefix(prefix, settings.candidate_limit)
        await self.cache.set(prefix, candidates)
        return {"candidates": candidates, "node": node, "cache": "miss"}

    async def suggest(self, prefix: str, limit: int, ranking: str = "basic") -> dict:
        start = time.perf_counter()
        prefix = prefix.lower().strip()
        info = await self._candidates(prefix)
        candidates = info["candidates"]

        if ranking == "recency":
            def blended(item: dict) -> float:
                return item["count"] + settings.recency_weight * self.trending.score_for(item["query"])
            ranked = sorted(candidates, key=blended, reverse=True)
        else:
            ranked = candidates  # already count-ordered from the DB/cache

        suggestions = ranked[:limit]
        metrics.counters.record_latency((time.perf_counter() - start) * 1000.0)
        return {
            "prefix": prefix,
            "ranking": ranking,
            "node": info["node"],
            "cache": info["cache"],
            "suggestions": suggestions,
        }
