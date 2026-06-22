"""Load-test the typeahead system and print the performance report numbers the
assignment asks for: suggest-path p50/p95/p99 latency, cache hit rate, DB read/write
counts, and the batch write-reduction ratio.

Usage (backend must be running and dataset loaded):
    python scripts/benchmark.py --base http://127.0.0.1:8099 \
        --suggest-requests 5000 --search-submissions 5000
"""
from __future__ import annotations

import argparse
import asyncio
import random
import time

import httpx

# Prefixes that exist in the synthetic dataset, with realistic repetition so the cache
# gets meaningful hit opportunities (a small set of hot prefixes + a long tail).
HOT_PREFIXES = ["ip", "iph", "lap", "gal", "head", "ssd", "mon", "key", "cam", "tv"]
TAIL_PREFIXES = ["app", "sam", "son", "log", "raz", "nik", "can", "des", "rou", "spe"]
SEARCH_QUERIES = [
    "iphone pro max", "galaxy ultra", "macbook air", "laptop gaming", "wireless headphones",
    "4k monitor", "mechanical keyboard", "noise cancelling earbuds", "ssd 1tb", "usb c charger",
]


async def reset_metrics_baseline(client, base):
    r = await client.get(f"{base}/metrics")
    return r.json()


async def run_suggest_load(client, base, n, concurrency):
    prefixes = HOT_PREFIXES * 5 + TAIL_PREFIXES  # weight toward hot keys
    sem = asyncio.Semaphore(concurrency)
    latencies: list[float] = []

    async def one():
        async with sem:
            p = random.choice(prefixes)
            ranking = random.choice(["basic", "recency"])
            t0 = time.perf_counter()
            await client.get(f"{base}/suggest", params={"q": p, "ranking": ranking})
            latencies.append((time.perf_counter() - t0) * 1000.0)

    await asyncio.gather(*(one() for _ in range(n)))
    return latencies


async def run_search_load(client, base, n, concurrency):
    sem = asyncio.Semaphore(concurrency)

    async def one():
        async with sem:
            q = random.choice(SEARCH_QUERIES)
            await client.post(f"{base}/search", json={"query": q})

    await asyncio.gather(*(one() for _ in range(n)))


def pct(sorted_vals, p):
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * (p / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8099")
    ap.add_argument("--suggest-requests", type=int, default=5000)
    ap.add_argument("--search-submissions", type=int, default=5000)
    ap.add_argument("--concurrency", type=int, default=50)
    args = ap.parse_args()

    async with httpx.AsyncClient(timeout=30) as client:
        before = await reset_metrics_baseline(client, args.base)

        print(f"Firing {args.suggest_requests} suggest requests "
              f"(concurrency {args.concurrency})...")
        lat = await run_suggest_load(client, args.base, args.suggest_requests, args.concurrency)

        print(f"Firing {args.search_submissions} search submissions...")
        await run_search_load(client, args.base, args.search_submissions, args.concurrency)
        # Give the periodic batch writer a moment to flush the tail.
        await asyncio.sleep(3)

        after = (await client.get(f"{args.base}/metrics")).json()

    lat.sort()
    suggest_delta_hits = after["cache_hits"] - before["cache_hits"]
    suggest_delta_miss = after["cache_misses"] - before["cache_misses"]
    total = suggest_delta_hits + suggest_delta_miss
    hit_rate = suggest_delta_hits / total if total else 0.0
    sub_delta = after["submissions_received"] - before["submissions_received"]
    write_delta = after["db_writes"] - before["db_writes"]

    print("\n================ PERFORMANCE REPORT ================")
    print("Suggest latency (client-measured, ms):")
    print(f"  p50={pct(lat,50):.2f}  p95={pct(lat,95):.2f}  p99={pct(lat,99):.2f}  max={lat[-1]:.2f}")
    print("\nCache (delta over this run):")
    print(f"  hits={suggest_delta_hits}  misses={suggest_delta_miss}  hit_rate={hit_rate:.1%}")
    print("\nBatch writes (delta over this run):")
    print(f"  submissions={sub_delta}  db_write_batches={write_delta}", end="")
    if write_delta:
        print(f"  write_reduction={sub_delta/write_delta:.1f}x")
    else:
        print("  (no flush captured; increase load or wait)")
    print("\nServer-side cumulative metrics:")
    print(f"  db_reads={after['db_reads']}  db_writes={after['db_writes']}")
    print(f"  server suggest p95={after['suggest_latency_ms'].get('p95')} ms")
    print("====================================================")


if __name__ == "__main__":
    asyncio.run(main())
