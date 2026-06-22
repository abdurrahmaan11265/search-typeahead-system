# Dataset

The system needs a dataset of `(query, count)` rows (≥100,000 per the assignment).

## How it's generated

`backend/app/ingest/gen_dataset.py` synthesizes **150,000 distinct e-commerce-style
queries** (brand + product + modifier combinations, e.g. `apple iphone pro wireless`).
Counts follow a **Zipf distribution** (a handful of very popular queries, a long tail),
which mirrors real search traffic and makes top-N ranking and trending behave realistically.

```bash
# from backend/ (venv active)
python -m app.ingest.gen_dataset --rows 150000 --out ../data/queries.csv
```

Output format (matches the assignment's example):

```
query,count
iphone 2025,21447
laptop price,16
...
```

## Loading into Postgres

```bash
python -m app.ingest.load_dataset --csv ../data/queries.csv
```

This streams the CSV via `COPY` into a temp staging table, then merges into `searches`
with an upsert (idempotent; re-running adds counts).

## Using a real dataset instead

Any CSV with a `query,count` header works. Public options:
- Wikipedia page titles + pageview counts
- A Kaggle e-commerce search-terms dataset
- AOL query logs (aggregate to query→count first)

Point `load_dataset.py --csv` at your file. The synthetic generator is the default so the
demo always runs without external downloads.
