# Search Typeahead System

A Google-style search typeahead built for the HLD assignment. It demonstrates a
low-latency prefix-suggestion API, a **distributed cache routed with consistent hashing**,
**recency-aware trending**, and **batched writes**, backed by a 150k-row dataset and a
React UI.

- **Backend:** Python + FastAPI
- **Primary store:** Postgres
- **Cache:** 3 real Redis nodes behind a consistent-hash ring
- **Frontend:** React (Vite)

See [docs/architecture.md](docs/architecture.md) for the design write-up (consistent
hashing, the five trending questions, batch-write failure trade-offs, and the performance
report).

---

## Screenshots

**Typeahead suggestions** — prefix `iph`, served from the distributed cache. The badge
(`⚡ cache hit · localhost:6391 · recency`) shows which Redis node consistent hashing routed
the prefix to, the cache hit, and the active ranking mode.

![Typeahead suggestions](docs/images/ui-typeahead.png)

**Trending searches** — recency-aware trending list shown on focus before any input.

![Trending searches](docs/images/ui-trending.png)

**Results page** — after submitting a search; the submission updates the query count
(batched) and the trending window.

![Results page](docs/images/ui-results.png)

**Consistent-hash ring** (`GET /cache/ring`) — 3,000 sample keys spread ~evenly across the
3 nodes (956 / 1000 / 1036) via 150 virtual nodes each, with live node health.

![Cache ring distribution](docs/images/cache-ring.png)

**Live metrics** (`GET /metrics`) — 97.96% cache hit rate, ~500× write reduction
(6,007 submissions → 12 batches), and server-side suggest p50/p95/p99 latency.

![Metrics](docs/images/metrics.png)

**Performance report** (`scripts/benchmark.py`) — 5,000 suggest requests + 5,000
submissions: 99.3% cache hit rate, 1666× write reduction, server-side suggest p95 ≈ 2 ms.

![Benchmark report](docs/images/benchmark.png)

---

## Quick start (one command)

```bash
docker compose up -d --build
```

That's it. This builds and starts everything — Postgres, 3 Redis nodes, the FastAPI
backend, and the React frontend — and **auto-seeds 150k rows on first start**. Wait for the
backend healthcheck to go healthy (`docker compose ps`; first run includes seeding, ~30–60s),
then open:

### 👉 http://localhost:8080

- Frontend (the app): <http://localhost:8080>
- Backend API + interactive docs: <http://localhost:8099/docs>

Seeding is idempotent — the dataset is generated once onto a named volume and only loaded
when the `searches` table is empty, so restarts don't double-count.

```bash
docker compose logs -f backend     # watch seeding + API startup
docker compose down                # stop (keeps data)
docker compose down -v             # stop and wipe the dataset + cache volumes
```

### Performance report

With the stack up (backend exposed on :8099):

```bash
python scripts/benchmark.py --suggest-requests 5000 --search-submissions 5000
```

### Tests

```bash
cd backend && python -m pytest -q
```

> **Port note:** services use 8080 (frontend), 8099 (backend), 5433 (Postgres),
> 6390-6392 (Redis) to avoid clashing with anything you may already run locally.

<details>
<summary><b>Local dev without Docker (optional)</b></summary>

```bash
# 1. infra only
docker compose up -d postgres redis-0 redis-1 redis-2

# 2. backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m app.ingest.gen_dataset --rows 150000 --out ../data/queries.csv
python -m app.ingest.load_dataset --csv ../data/queries.csv
uvicorn app.main:app --host 127.0.0.1 --port 8099

# 3. frontend (Vite dev server on http://localhost:5180, proxies the API to :8099)
cd frontend && npm install && npm run dev
```
</details>

---

## API

| Method & Path | Purpose | Notes |
|---------------|---------|-------|
| `GET /suggest?q=<prefix>&ranking=basic\|recency` | Top-10 prefix suggestions | Read-through distributed cache; `basic` = by count, `recency` = recency-aware. Empty `q` returns trending. |
| `POST /search` `{"query": "..."}` | Submit a search | Returns `{"message":"Searched"}`; enqueues a batched count update + a trending event. |
| `GET /cache/debug?prefix=<p>` | Cache routing debug | Returns the responsible node (consistent hashing) and hit/miss. |
| `GET /cache/ring` | Ring diagnostics | Key distribution across nodes + live node health. |
| `GET /trending` | Current trending searches | Recency-aware; falls back to all-time popular when idle. |
| `GET /metrics` | Performance counters | Cache hit rate, DB read/write counts, write-reduction, suggest p50/p95/p99. |
| `GET /health` | Liveness | |

### Examples

```bash
curl "http://127.0.0.1:8099/suggest?q=iph"                 # first call: cache miss
curl "http://127.0.0.1:8099/suggest?q=iph"                 # second: cache hit
curl "http://127.0.0.1:8099/suggest?q=iphone&ranking=recency"
curl -X POST http://127.0.0.1:8099/search -H 'Content-Type: application/json' -d '{"query":"iphone pro max"}'
curl "http://127.0.0.1:8099/cache/debug?prefix=iph"
curl "http://127.0.0.1:8099/trending"
curl "http://127.0.0.1:8099/metrics"
```

---

## Demonstrating the headline behaviors

**Cache hit/miss + consistent-hash routing**
```bash
curl "http://127.0.0.1:8099/cache/debug?prefix=lap"   # status: miss, shows responsible_node
curl "http://127.0.0.1:8099/suggest?q=lap"            # populates that node
curl "http://127.0.0.1:8099/cache/debug?prefix=lap"   # status: hit
```

**Cache node failure → no data loss**
```bash
docker stop typeahead_redis_1
curl "http://127.0.0.1:8099/suggest?q=iph"            # still works (recomputed from Postgres, cache: miss)
docker start typeahead_redis_1
```

**Recency trending**
```bash
for i in $(seq 1 200); do curl -s -X POST localhost:8099/search -H 'Content-Type: application/json' -d '{"query":"iphone pro max"}' >/dev/null; done
curl localhost:8099/trending                          # "iphone pro max" surges to the top, then decays over time
```

**Batch write reduction** — visible in `/metrics` as `submissions_received` vs `db_writes`.

---

## Repository layout

```
backend/      FastAPI app (api/, core/, db/, ingest/), tests/
frontend/     Vite + React UI
scripts/      benchmark.py (performance report)
data/         dataset + dataset README
docs/         architecture & design write-up
docker-compose.yml
```

## AI use & integrity

AI assistance was used to scaffold and accelerate implementation; the design (consistent
hashing, sliding-window trending, WAL-backed batching) and its trade-offs are documented
in `docs/architecture.md` and reflect the author's understanding of the system.
