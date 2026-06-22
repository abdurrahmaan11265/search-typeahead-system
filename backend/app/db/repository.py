"""Data-access layer over the Postgres primary store.

Every method that touches the DB increments a metrics counter so we can later report
how effective the cache + batch writer are at reducing DB load (a rubric requirement).
"""
from __future__ import annotations

import asyncpg

from app.core import metrics
from app.core.config import settings


class Repository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    @classmethod
    async def create(cls) -> "Repository":
        pool = await asyncpg.create_pool(settings.pg_dsn, min_size=2, max_size=10)
        return cls(pool)

    async def close(self) -> None:
        await self.pool.close()

    async def init_schema(self, schema_sql: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(schema_sql)

    async def top_k_for_prefix(self, prefix: str, k: int = 10) -> list[dict]:
        """Top-k queries matching `prefix`, ordered by count desc. This is the
        cache-miss path for /suggest, so it counts as a DB read."""
        metrics.counters.db_reads += 1
        # `query LIKE $1` with a 'prefix%' pattern uses the text_pattern_ops index.
        rows = await self.pool.fetch(
            """
            SELECT query, count FROM searches
            WHERE query LIKE $1
            ORDER BY count DESC, query ASC
            LIMIT $2
            """,
            prefix + "%",
            k,
        )
        return [{"query": r["query"], "count": r["count"]} for r in rows]

    async def global_top_k(self, k: int = 10) -> list[dict]:
        """All-time most popular queries (basic trending / warmup)."""
        metrics.counters.db_reads += 1
        rows = await self.pool.fetch(
            "SELECT query, count FROM searches ORDER BY count DESC, query ASC LIMIT $1",
            k,
        )
        return [{"query": r["query"], "count": r["count"]} for r in rows]

    async def bulk_upsert(self, counts: dict[str, int]) -> int:
        """Apply a batch of aggregated increments in a SINGLE statement.

        This is the only write path. `counts` maps query -> increment. Returns the
        number of distinct queries written (one logical batch = one db_writes++)."""
        if not counts:
            return 0
        metrics.counters.db_writes += 1
        records = list(counts.items())
        async with self.pool.acquire() as conn:
            await conn.executemany(
                """
                INSERT INTO searches (query, count) VALUES ($1, $2)
                ON CONFLICT (query) DO UPDATE SET count = searches.count + EXCLUDED.count
                """,
                records,
            )
        return len(records)

    async def count_rows(self) -> int:
        return await self.pool.fetchval("SELECT count(*) FROM searches")
