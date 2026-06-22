# Search Typeahead System — Project Report

A Google-style, low-latency prefix-suggestion service with a **distributed cache routed by
consistent hashing**, **recency-aware trending**, and **batched writes**, backed by a
150k-row dataset and a React UI.

**Stack:** FastAPI · Postgres · Redis ×3 (consistent-hash ring) · React (Vite) · fully Dockerized.

> Runs with a single command — `docker compose up -d --build` — which auto-seeds 150k rows
> and serves the app at <http://localhost:8080>.

---

## 1. Architecture

Five cooperating components sit behind a FastAPI app. The **suggestion service** is the
low-latency hot path (read-through distributed cache); the **batch writer** is the only write
path; the **trending engine** re-ranks at read time; **Postgres** is the single source of
truth and the **cache is purely derived state**.

![Architecture diagram](images/architecture.svg)

*End-to-end data flow: read-through suggestion cache routed by a consistent-hash ring over 3
Redis nodes, recency-aware trending, and a WAL-backed batch writer that bulk-upserts to the
authoritative Postgres store.*

| Component | File | Role |
|-----------|------|------|
| Primary store | `db/repository.py`, `db/schema.sql` | Authoritative `query→count`. Prefix top-k via `LIKE 'p%'` on a `text_pattern_ops` index. |
| Consistent-hash ring | `core/consistent_hash.py` | Maps a prefix → owning cache node. 150 virtual nodes per physical node. |
| Distributed cache | `core/cache.py` | Per-node Redis clients; read-through `prefix → top-N` cache. |
| Suggestion service | `core/suggestions.py` | Read-through cache + basic/recency ranking. The low-latency hot path. |
| Trending engine | `core/trending.py` | Sliding-window, time-decayed recency scoring. |
| Batch writer | `core/batch_writer.py` | Buffers + aggregates submissions; flushes in bulk; Redis WAL for recovery. |
| Metrics | `core/metrics.py` | Cache hit/miss, DB read/write counts, latency percentiles. |

---

## 2. Dataset — source & loading

The system uses a dataset of `(query, count)` rows (≥100,000 required; we ship **150,000**).
It is synthesized by `backend/app/ingest/gen_dataset.py` from e-commerce vocabulary
(brand + product + modifier combinations, e.g. `apple iphone pro wireless`), so prefixes share
branches like a real typeahead tree.

Counts follow a **Zipf distribution** (a few very popular queries, a long tail), scaled so the
most popular query is ~1.2M — matching the spec's example format and making top-N ranking and
trending behave realistically. Any CSV with a `query,count` header also works (e.g. Wikipedia
pageviews, a Kaggle e-commerce search-terms set, or aggregated AOL query logs).

**Loading.** The loader streams the CSV via Postgres `COPY` into a temp staging table, then
merges into `searches` with an idempotent upsert (re-running adds counts).

```bash
# Automatic (Docker): seeded on first start, idempotent (skips if table already populated)
docker compose up -d --build

# Manual
python -m app.ingest.gen_dataset --rows 150000 --out ../data/queries.csv
python -m app.ingest.load_dataset --csv ../data/queries.csv
```

Schema (left-anchored prefix lookups are index-backed via `text_pattern_ops`):

```sql
CREATE TABLE IF NOT EXISTS searches (
    query TEXT PRIMARY KEY,
    count BIGINT NOT NULL DEFAULT 0
);
CREATE INDEX idx_searches_query_prefix ON searches (query text_pattern_ops);
CREATE INDEX idx_searches_count_desc   ON searches (count DESC);
```

---

## 3. API documentation

| Method & Path | Purpose | Notes / Response |
|---------------|---------|------------------|
| `GET /suggest?q=<prefix>&ranking=basic\|recency` | Top-10 prefix suggestions | Read-through distributed cache. `basic` = by all-time count; `recency` = recency-aware re-rank. Empty `q` returns trending. Returns the responsible node + cache hit/miss. |
| `POST /search` `{"query":"..."}` | Submit a search | Returns `{"message":"Searched"}`; enqueues a batched count update + a trending event. |
| `GET /cache/debug?prefix=<p>` | Cache routing debug | Returns the responsible node (consistent hashing) and hit/miss for the prefix. |
| `GET /cache/ring` | Ring diagnostics | Key distribution across nodes + live node health. |
| `GET /trending` | Current trending searches | Recency-aware; falls back to all-time popular when idle. |
| `GET /metrics` | Performance counters | Cache hit rate, DB read/write counts, write-reduction, suggest p50/p95/p99. |
| `GET /health` | Liveness | `{"status":"ok"}` |

Interactive OpenAPI docs are served at `/docs`.

```bash
curl "http://127.0.0.1:8099/suggest?q=iph"                     # first call: cache miss
curl "http://127.0.0.1:8099/suggest?q=iph"                     # second: cache hit
curl "http://127.0.0.1:8099/suggest?q=iphone&ranking=recency"
curl -X POST :8099/search -H 'Content-Type: application/json' -d '{"query":"iphone pro max"}'
curl "http://127.0.0.1:8099/cache/debug?prefix=iph"
```

---

## 4. Design choices & trade-offs

### 4.1 Distributed cache + consistent hashing

**Key = prefix, value = top-N candidate suggestions (JSON).** A prefix routes to a single
owning node, so reads/writes for the same prefix always hit the same Redis instance.

**Why read-through (lazy population), not cache-aside / write-through / write-behind:** the
prefix space is enormous (every prefix of every query) but access is heavily skewed (Zipf) —
only a small hot set of prefixes is ever typed. Read-through caches a prefix lazily on its
first miss, so we store *only* what is actually requested rather than pre-warming millions of
cold prefixes. A miss is cheap (one index-backed `LIKE 'p%'` query), keeping the cache a
disposable, derived layer — which is what makes the failure story work. We deliberately do
**not** write-through on `POST /search` (that would amplify a Redis write onto every submission
and couple the write path to cache latency); instead the batch writer **invalidates** affected
prefixes when counts change on flush, so they re-populate read-through on the next request.
Trade-off: the first request for a cold prefix pays the DB-miss latency, but at the measured
~99% hit rate that is rare.

**Why consistent hashing (not `hash % N`):** with modulo hashing, changing the node count
remaps almost every key. The ring places each physical node at 150 positions (virtual nodes);
a key is owned by the first node clockwise from its hash. Adding/removing a node only moves
~1/N of keys, and virtual nodes keep the distribution even.

**Failure behavior (verified):** the cache is *derived* state. If a node is down, its prefixes
simply read as a miss and are recomputed from Postgres — **no primary data is ever lost by
losing a cache node.**

### 4.2 Trending searches (recency-aware) — the five required points

A **sliding window of fixed-width time buckets** (60s buckets, 60-bucket window). Each
submission increments the current bucket's counter:

```
score(q) = Σ_buckets  count(q, bucket) · e^(−λ · age_in_buckets)      (λ = 0.05)
```

1. **Tracking recent searches** — per-query counters bucketed by minute; only buckets inside the window are retained.
2. **How recency affects ranking** — newer buckets carry exponentially more weight via the decay term, so a burst now outranks the same volume an hour ago.
3. **Avoiding permanent over-ranking of spikes** — a spike's buckets age, decay toward zero, and are pruned once they leave the window; a 5-minute-popular query naturally falls off (unit-tested).
4. **Cache update/invalidation when rankings change** — recency re-ranking is applied **at read time** over the cached candidate list, so trending freshness costs *zero* cache churn. The prefix cache is invalidated only when counts actually change (on batch flush).
5. **Trade-offs (freshness vs latency vs complexity)** — bucket width trades freshness for memory/CPU; read-time re-ranking keeps the suggest path fast and the cache stable at the cost of a tiny per-request blend over ≤25 candidates.

**Basic vs enhanced** ship behind the same `GET /suggest` endpoint: `ranking=basic` → ordered
by all-time count; `ranking=recency` → `blended = count + RECENCY_WEIGHT · recent_score`,
re-sorted.

### 4.3 Batch writes & failure trade-offs

**Pipeline:** `POST /search` → append to a Redis WAL list **and** an in-memory aggregation
buffer → flush when the buffer reaches `BATCH_SIZE` (500) **or** every `FLUSH_INTERVAL` (2s) →
single bulk `INSERT … ON CONFLICT DO UPDATE` → invalidate affected prefix caches → trim the
persisted entries from the WAL. Repeated queries are aggregated before writing, so N
submissions become +N in one statement.

- A pure in-memory buffer would lose all unflushed counts on crash.
- We mitigate with a **Redis-backed write-ahead log**: every submission is appended to a Redis list *before* acknowledgement, and the WAL is trimmed only *after* the bulk upsert commits. On startup the WAL is replayed.
- A crash therefore loses at most the single in-flight Redis op, not a whole batch.
- **Trade-off:** this yields **at-least-once** semantics — a crash mid-flush replays the batch, and since the UPSERT is additive it can slightly over-count. Acceptable for approximate popularity signals; a stricter design would attach per-submission ids and dedupe (durability vs. exactly-once).

---

## 5. Performance report

Representative run on a laptop against the 150k-row dataset:
`python scripts/benchmark.py --suggest-requests 5000 --search-submissions 5000`.

| Metric | Value |
|--------|-------|
| Cache hit rate | **99.3%** |
| Server-side suggest p95 | **~2 ms** |
| DB reads (cache misses only) | tens, not thousands (160 over the run) |
| Submissions → DB write batches | **5000 → 3 (1666× write reduction)** |
| Ring key distribution (3k keys / 3 nodes) | 956 / 1000 / 1036 |

> Client-measured latency is higher (~36 ms p50) because it includes local async-client
> queueing at concurrency 50; the server-side percentile from `/metrics` is the true
> suggestion latency.

![Benchmark report](images/benchmark.png)

![Live metrics](images/metrics.png)

![Consistent-hash ring distribution](images/cache-ring.png)

---

## Appendix — UI screenshots

![Typeahead suggestions](images/ui-typeahead.png)

*Typeahead suggestions for prefix `iph`; the badge shows the cache hit, the Redis node
consistent hashing routed to, and the active ranking mode.*

![Trending searches](images/ui-trending.png)

*Recency-aware trending searches.*

![Results page](images/ui-results.png)

*Results page after submitting a search (count updated via batch + trending window).*
