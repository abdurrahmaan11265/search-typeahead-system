"""Idempotent startup seeding for the Docker stack.

On container start we want the database populated automatically, but we must NOT re-load
on every restart (the upsert is additive and would inflate counts). So this script:

  1. generates the synthetic CSV if it isn't already on the (persisted) data volume, then
  2. loads it into Postgres ONLY if the `searches` table is currently empty.

Run as: ``python -m app.ingest.seed``
"""
from __future__ import annotations

import asyncio
import csv
import os

import asyncpg

from app.core.config import settings
from app.ingest import gen_dataset
from app.ingest.load_dataset import load

ROWS = int(os.getenv("TYPEAHEAD_SEED_ROWS", "150000"))
CSV_PATH = os.getenv("TYPEAHEAD_SEED_CSV", "/data/queries.csv")


async def _table_has_rows() -> bool:
    conn = await asyncpg.connect(settings.pg_dsn)
    try:
        if not await conn.fetchval("SELECT to_regclass('public.searches')"):
            return False
        n = await conn.fetchval("SELECT count(*) FROM searches")
        return bool(n and n > 0)
    finally:
        await conn.close()


def _ensure_csv() -> None:
    if os.path.exists(CSV_PATH):
        print(f"[seed] dataset already present at {CSV_PATH}")
        return
    os.makedirs(os.path.dirname(os.path.abspath(CSV_PATH)), exist_ok=True)
    print(f"[seed] generating {ROWS} rows -> {CSV_PATH}")
    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["query", "count"])
        for query, count in gen_dataset.generate(ROWS):
            w.writerow([query, count])


async def main() -> None:
    if await _table_has_rows():
        print("[seed] searches table already populated; skipping seed.")
        return
    _ensure_csv()
    print(f"[seed] loading {CSV_PATH} into Postgres ...")
    await load(CSV_PATH)
    print("[seed] done.")


if __name__ == "__main__":
    asyncio.run(main())
