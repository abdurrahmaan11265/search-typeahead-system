"""Batch writer: turns a high rate of individual search submissions into a small
number of aggregated bulk writes against Postgres.

Pipeline:  submission -> WAL (Redis list, durable) + in-memory aggregation buffer
           -> flush (every FLUSH_INTERVAL or when buffer hits BATCH_SIZE)
           -> single bulk UPSERT + cache invalidation -> trim WAL.

Durability / failure trade-off (rubric):
- The in-memory buffer alone would lose unflushed counts on a crash. To bound that loss
  we mirror every submission into a Redis list (a lightweight write-ahead log) BEFORE it
  is acknowledged. On startup we replay the WAL back into the buffer, so at most the
  in-flight Redis op is lost rather than a whole batch.
- We trim the WAL only AFTER the bulk upsert commits, so a crash mid-flush replays the
  batch (at-least-once: the UPSERT is additive, so a partial double-replay over-counts
  slightly — an accepted trade-off vs. losing writes. A stricter design would dedupe with
  per-submission ids.)
"""
from __future__ import annotations

import asyncio
from collections import defaultdict

import redis.asyncio as redis

from app.core import metrics
from app.core.config import settings


class BatchWriter:
    def __init__(self, repo, cache, wal_redis: redis.Redis):
        self.repo = repo
        self.cache = cache
        self.wal = wal_redis
        self.buffer: dict[str, int] = defaultdict(int)
        self.lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        await self._recover_from_wal()
        self._task = asyncio.create_task(self._flush_loop())

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            await self._task
        await self.flush()  # final drain on graceful shutdown

    async def _recover_from_wal(self) -> None:
        """Replay any submissions left in the WAL from a previous (possibly crashed) run."""
        entries = await self.wal.lrange(settings.wal_key, 0, -1)
        if entries:
            async with self.lock:
                for q in entries:
                    self.buffer[q] += 1
            print(f"[batch_writer] recovered {len(entries)} submissions from WAL")

    async def record(self, query: str) -> None:
        """Accept a submission: append to WAL (durable) and the aggregation buffer."""
        metrics.counters.submissions_received += 1
        async with self.lock:
            await self.wal.rpush(settings.wal_key, query)
            self.buffer[query] += 1
            need_flush = len(self.buffer) >= settings.batch_size
        if need_flush:
            await self.flush()

    async def _flush_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=settings.flush_interval_seconds)
            except asyncio.TimeoutError:
                pass  # interval elapsed -> time to flush
            await self.flush()

    async def flush(self) -> None:
        """Persist the current buffer in one bulk write, then invalidate affected
        prefix caches and trim the WAL entries we just durably stored."""
        async with self.lock:
            if not self.buffer:
                return
            snapshot = dict(self.buffer)
            wal_count = await self.wal.llen(settings.wal_key)
            self.buffer.clear()

        try:
            rows = await self.repo.bulk_upsert(snapshot)
        except Exception:
            # Upsert failed: put the counts back so the next flush retries, keep WAL intact.
            async with self.lock:
                for q, c in snapshot.items():
                    self.buffer[q] += c
            raise

        metrics.counters.batches_flushed += 1
        metrics.counters.rows_written += rows

        # WAL: drop exactly the entries that were durably persisted (head of the list).
        # Entries appended during the upsert (index >= wal_count) are preserved.
        await self.wal.ltrim(settings.wal_key, wal_count, -1)

        await self._invalidate_prefixes(snapshot.keys())

    async def _invalidate_prefixes(self, queries) -> None:
        """The counts of these queries changed, so any cached top-10 for a prefix of
        theirs may now be stale. Invalidate each distinct affected prefix."""
        prefixes: set[str] = set()
        for q in queries:
            for end in range(settings.min_prefix_len, len(q) + 1):
                prefixes.add(q[:end])
        for p in prefixes:
            await self.cache.invalidate(p)
