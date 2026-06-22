"""FastAPI entrypoint. Wires the primary store, distributed cache, batch writer and
trending engine together at startup and exposes the API routers."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

import redis.asyncio as redis
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import cache_debug, metrics_api, search, suggest, trending
from app.core.batch_writer import BatchWriter
from app.core.cache import DistributedCache
from app.core.config import settings
from app.core.suggestions import SuggestionService
from app.core.trending import TrendingEngine
from app.db.repository import Repository
from app.state import AppState

SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "db", "schema.sql")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- primary store ---
    repo = await Repository.create()
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        await repo.init_schema(f.read())

    # --- distributed cache (ring over the Redis nodes) ---
    cache = DistributedCache(
        settings.redis_node_list, settings.ring_virtual_nodes, settings.cache_ttl_seconds
    )

    # --- WAL store for the batch writer (reuse the first Redis node) ---
    wal_redis = redis.from_url(settings.redis_node_list[0], decode_responses=True)

    # --- trending + batch writer + suggestions ---
    trending_engine = TrendingEngine(repo)
    batch_writer = BatchWriter(repo, cache, wal_redis)
    suggestions = SuggestionService(repo, cache, trending_engine)

    await trending_engine.start()
    await batch_writer.start()

    app.state.app = AppState(
        repo=repo,
        cache=cache,
        trending=trending_engine,
        batch_writer=batch_writer,
        suggestions=suggestions,
    )
    try:
        yield
    finally:
        await batch_writer.stop()
        await trending_engine.stop()
        await cache.close()
        await wal_redis.aclose()
        await repo.close()


app = FastAPI(title="Search Typeahead System", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(suggest.router)
app.include_router(search.router)
app.include_router(cache_debug.router)
app.include_router(trending.router)
app.include_router(metrics_api.router)


@app.get("/health")
async def health():
    return {"status": "ok"}
