#!/bin/sh
# Seed the database (idempotent — skips if already populated) then start the API.
set -e

echo "[entrypoint] seeding database ..."
python -m app.ingest.seed

echo "[entrypoint] starting API on 0.0.0.0:8099 ..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8099
