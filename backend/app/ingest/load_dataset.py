"""Load a (query, count) CSV into Postgres using a fast COPY into a temp table
followed by an upsert merge. Idempotent: re-running adds counts on conflict.

Usage:
    python -m app.ingest.load_dataset --csv data/queries.csv
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import os

import asyncpg

from app.core.config import settings

SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "..", "db", "schema.sql")


async def load(csv_path: str) -> None:
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        schema_sql = f.read()

    conn = await asyncpg.connect(settings.pg_dsn)
    try:
        await conn.execute(schema_sql)

        # Stream the CSV into a list of records (query, count).
        records: list[tuple[str, int]] = []
        with open(csv_path, encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader, None)  # skip header row
            for row in reader:
                if len(row) < 2:
                    continue
                query = row[0].strip()
                if not query:
                    continue
                try:
                    count = int(row[1])
                except ValueError:
                    continue
                records.append((query, count))

        print(f"Parsed {len(records)} rows from {csv_path}")

        # COPY into a temp staging table, then merge -> handles duplicates in the file too.
        # Temp table is created inside the transaction so ON COMMIT DROP cleans it up at the end.
        async with conn.transaction():
            await conn.execute(
                "CREATE TEMP TABLE staging (query TEXT, count BIGINT) ON COMMIT DROP"
            )
            await conn.copy_records_to_table("staging", records=records, columns=["query", "count"])
            await conn.execute(
                """
                INSERT INTO searches (query, count)
                SELECT query, SUM(count) FROM staging GROUP BY query
                ON CONFLICT (query) DO UPDATE SET count = searches.count + EXCLUDED.count
                """
            )
        total = await conn.fetchval("SELECT count(*) FROM searches")
        print(f"Done. searches table now has {total} distinct queries.")
    finally:
        await conn.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="data/queries.csv")
    args = ap.parse_args()
    asyncio.run(load(args.csv))


if __name__ == "__main__":
    main()
