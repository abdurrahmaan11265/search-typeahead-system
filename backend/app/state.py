"""Holds the wired-up singletons (repo, cache, batch writer, trending, suggestions)
so routers can reach them via `request.app.state` without circular imports."""
from __future__ import annotations

from dataclasses import dataclass

from app.core.batch_writer import BatchWriter
from app.core.cache import DistributedCache
from app.core.suggestions import SuggestionService
from app.core.trending import TrendingEngine
from app.db.repository import Repository


@dataclass
class AppState:
    repo: Repository
    cache: DistributedCache
    trending: TrendingEngine
    batch_writer: BatchWriter
    suggestions: SuggestionService
