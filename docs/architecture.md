# Architecture & Design

## System overview

![Architecture diagram](images/architecture.svg)

## Component responsibilities

| Component | File | Role |
|-----------|------|------|
| Primary store | `db/repository.py`, `db/schema.sql` | Authoritative `query→count`. Prefix top-k via `LIKE 'p%'` on a `text_pattern_ops` index. |
| Consistent-hash ring | `core/consistent_hash.py` | Maps a prefix → owning cache node. 150 virtual nodes/node. |
| Distributed cache | `core/cache.py` | Per-node Redis clients; read-through `prefix → top-N` cache. |
| Suggestion service | `core/suggestions.py` | Read-through cache + basic/recency ranking. The low-latency hot path. |
| Trending engine | `core/trending.py` | Sliding-window, time-decayed recency scoring. |
| Batch writer | `core/batch_writer.py` | Buffers + aggregates submissions; flushes in bulk; Redis WAL for recovery. |
| Metrics | `core/metrics.py` | Cache hit/miss, DB read/write counts, latency percentiles. |

---

## Distributed cache + consistent hashing

**Key = prefix, value = top-N candidate suggestions (JSON).** A prefix is routed to a
single owning node by the ring, so reads/writes for the same prefix always hit the same
Redis instance.

**Why read-through (lazy population), not cache-aside / write-through / write-behind:**
the prefix space is enormous (every prefix of every query) but access is heavily skewed
(Zipf) — only a small hot set of prefixes is ever typed. Read-through populates a prefix
lazily on its first miss, so we cache *only* what is actually requested instead of trying
to pre-warm millions of cold prefixes. A miss is cheap (one index-backed `LIKE 'p%'` query),
so the cache stays a disposable, derived layer — which is exactly what makes the failure
story work. We deliberately do **not** write-through on `POST /search`: that would amplify a
Redis write onto every submission and couple the write path to cache latency. Instead the
batch writer **invalidates** the affected prefixes when counts actually change (on flush), so
they re-populate read-through on the next request. The trade-off: the first request for a
cold prefix pays the DB-miss latency, but at the measured ~99% hit rate that is rare.

**Why consistent hashing (not `hash % N`):** with modulo hashing, changing the node count
remaps almost every key. The ring places each physical node at 150 positions
(virtual nodes); a key is owned by the first node clockwise from its hash. Adding/removing
a node only moves the ~1/N of keys adjacent to that node's positions. Virtual nodes keep
the distribution even — measured spread across 3 nodes for 3,000 sample keys was
≈956 / 1000 / 1036 (`GET /cache/ring`).

**Failure behavior (verified):** the cache is *derived* state. If a node is down or
removed, its prefixes simply read as a miss and are recomputed from Postgres. Stopping
`redis-1` and querying a prefix it owns still returns correct results (as a `miss`).
**No primary data is ever lost by losing a cache node.**

`GET /cache/debug?prefix=ip` returns the responsible node and hit/miss — direct evidence
of routing.

---

## Trending searches (recency-aware) — the five required points

The engine keeps a **sliding window of fixed-width time buckets** (default 60s buckets,
60-bucket window). Each submission increments the current bucket's counter for that query.

```
score(q) = Σ_buckets  count(q, bucket) · e^(-λ · age_in_buckets)      (λ = 0.05)
```

1. **How recent searches are tracked** — per-query counters bucketed by minute; only
   buckets inside the window are retained.
2. **How recent activity affects ranking** — newer buckets carry exponentially more
   weight via the decay term, so a burst now outranks the same volume an hour ago.
3. **Avoiding permanent over-ranking of short-lived spikes** — a spike's buckets age,
   their weight decays toward zero, and once they leave the window they are pruned
   entirely. A query popular for five minutes naturally falls off; it cannot ride
   all-time popularity forever (unit-tested in `tests/test_trending.py`).
4. **Cache update/invalidation when rankings change** — the trending *list* is recomputed
   on a short interval (5s) and cached in-process. Crucially, prefix suggestion caches are
   **not** invalidated on recency changes: recency re-ranking is applied **at read time**
   on top of the count-ordered candidate list. So trending freshness costs zero cache
   churn. The prefix cache is invalidated only when counts actually change (batch flush).
5. **Trade-offs (freshness vs latency vs complexity)** — bucket width trades freshness for
   memory/CPU. Read-time re-ranking keeps the suggest path fast and the cache stable, at
   the cost of a tiny per-request blend computation over ≤25 candidates. Recompute interval
   trades trending freshness for background load.

**Basic vs enhanced ranking** are both shipped behind the same `GET /suggest` endpoint:
- `ranking=basic` → candidates already ordered by all-time count.
- `ranking=recency` → `blended = count + RECENCY_WEIGHT · recent_score`, re-sorted.

---

## Batch writes

**Pipeline:** `POST /search` → append to Redis WAL list **and** in-memory aggregation
buffer → flush when the buffer reaches `BATCH_SIZE` (500) **or** every `FLUSH_INTERVAL`
(2s) → single bulk `INSERT … ON CONFLICT DO UPDATE` → invalidate affected prefix caches →
trim the persisted entries from the WAL.

**Write reduction:** repeated queries are aggregated before writing, so N submissions of
the same query become +N in one statement. Measured: **5,000 submissions → 3 bulk writes
(1666× reduction)** (`scripts/benchmark.py`).

**Failure trade-offs (what if the app crashes before a flush?):**
- A pure in-memory buffer would lose all unflushed counts on crash.
- We mitigate with a **Redis-backed write-ahead log**: every submission is appended to a
  Redis list *before* being acknowledged, and the WAL is trimmed only *after* the bulk
  upsert commits. On startup the WAL is replayed into the buffer.
- Therefore a crash loses at most the single in-flight Redis op, not a whole batch.
- The cost is **at-least-once** semantics: a crash mid-flush replays the batch, and since
  the UPSERT is additive this can slightly over-count. We accept this (counts are
  approximate popularity signals); a stricter design would attach per-submission ids and
  dedupe. This is the classic **durability vs. latency/exactly-once** trade-off.

---

## Performance (representative run on a laptop, 150k-row dataset)

`python scripts/benchmark.py --suggest-requests 5000 --search-submissions 5000`

| Metric | Value |
|--------|-------|
| Cache hit rate | **99.3%** |
| Server-side suggest p95 | **~2 ms** |
| DB reads (cache misses only) | tens, not thousands (160 over the run) |
| Submissions → DB write batches | 5000 → 3 (**1666× write reduction**) |
| Ring key distribution (3k keys / 3 nodes) | 956 / 1000 / 1036 |

(Client-measured latency is higher — ~36 ms p50 — because it includes local async-client
queueing at concurrency 50; the server-side percentile from `/metrics` is the true
suggestion latency.)
