"""Recency-aware trending engine (targets the +20% bonus).

Model: a sliding window of fixed-width time buckets. Each search submission increments
the current bucket's counter for that query. A query's trending score is the
exponentially-decayed sum of its bucket counts:

    score(q) = Σ_buckets  count(q, bucket) · e^(-λ · age_in_buckets)

This directly answers the assignment's five questions:
  1. Recent searches are tracked as per-bucket counters (default 60s buckets).
  2. Recency affects ranking because newer buckets carry exponentially more weight.
  3. A short-lived spike cannot dominate forever: its buckets age out of the window
     (pruned) and their weight decays toward zero, so the query naturally falls off.
  4. Cache impact: the trending *list* is recomputed on a short interval and cached with
     a short TTL. Prefix suggestion caches are NOT invalidated by recency changes —
     recency re-ranking is applied at read time on top of the count-ordered candidates
     (see suggestions service), so trending freshness costs no extra cache churn.
  5. Trade-off: bucket width vs. count = freshness vs. memory/CPU; read-time re-ranking
     keeps the suggest path fast and the cache stable at the cost of a small per-request
     blend computation.
"""
from __future__ import annotations

import asyncio
import math
import time
from collections import Counter, defaultdict

from app.core.config import settings


class TrendingEngine:
    def __init__(self, repo):
        self.repo = repo
        # bucket_id -> Counter(query -> count) for buckets within the window
        self.buckets: dict[int, Counter] = defaultdict(Counter)
        self.lock = asyncio.Lock()
        self._cached_list: list[dict] = []
        self._cached_scores: dict[str, float] = {}
        self._alltime_fallback: list[dict] = []  # computed once; reused when no recent activity
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    def _now_bucket(self) -> int:
        return int(time.time() // settings.trending_bucket_seconds)

    async def start(self) -> None:
        # Warm the trending list from all-time popularity so it's non-empty on boot.
        # Cached once and reused as the fallback to avoid a DB read every recompute tick.
        self._alltime_fallback = await self.repo.global_top_k(settings.trending_top_n)
        self._cached_list = self._alltime_fallback
        self._task = asyncio.create_task(self._recompute_loop())

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            await self._task

    async def record(self, query: str) -> None:
        bucket = self._now_bucket()
        async with self.lock:
            self.buckets[bucket][query] += 1
            self._prune(bucket)

    def _prune(self, now_bucket: int) -> None:
        cutoff = now_bucket - settings.trending_window_buckets
        for b in [b for b in self.buckets if b <= cutoff]:
            del self.buckets[b]

    def _compute_scores(self) -> dict[str, float]:
        now_bucket = self._now_bucket()
        scores: dict[str, float] = defaultdict(float)
        for bucket, counter in self.buckets.items():
            age = now_bucket - bucket
            if age < 0 or age > settings.trending_window_buckets:
                continue
            weight = math.exp(-settings.trending_decay_lambda * age)
            for query, c in counter.items():
                scores[query] += c * weight
        return scores

    async def _recompute_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=settings.trending_recompute_seconds)
            except asyncio.TimeoutError:
                pass
            await self.recompute()

    async def recompute(self) -> None:
        async with self.lock:
            self._prune(self._now_bucket())
            scores = self._compute_scores()
        self._cached_scores = dict(scores)
        if scores:
            ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
            self._cached_list = [
                {"query": q, "score": round(s, 3)} for q, s in ranked[: settings.trending_top_n]
            ]
        else:
            # No recent activity in the window -> reuse the cached all-time popular list.
            self._cached_list = self._alltime_fallback

    def get_trending(self) -> list[dict]:
        return self._cached_list

    def score_for(self, query: str) -> float:
        """Recent-activity score for a single query (0 if no recent searches).
        Used by the suggestions service to blend recency into enhanced ranking."""
        return self._cached_scores.get(query, 0.0)
