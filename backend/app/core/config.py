"""Central configuration, loaded from environment variables (with sensible defaults
that match docker-compose.yml). Override any value via env or a .env file."""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="TYPEAHEAD_", extra="ignore")

    # --- Primary store (Postgres) ---
    pg_dsn: str = "postgresql://typeahead:typeahead@localhost:5433/typeahead"

    # --- Distributed cache: the logical Redis nodes the ring routes across ---
    # Comma-separated list of redis URLs. Each is an independent node on the ring.
    redis_nodes: str = "redis://localhost:6390,redis://localhost:6391,redis://localhost:6392"
    cache_ttl_seconds: int = 300
    ring_virtual_nodes: int = 150  # replicas per physical node on the hash ring

    # --- Suggestions ---
    suggest_limit: int = 10
    candidate_limit: int = 25   # top-N candidates cached per prefix; enough headroom to re-rank
    min_prefix_len: int = 1
    recency_weight: float = 50.0  # how strongly recent activity boosts enhanced ranking

    # --- Batch writer ---
    batch_size: int = 500            # flush when buffer reaches this many aggregated entries
    flush_interval_seconds: float = 2.0
    wal_key: str = "typeahead:wal"   # Redis list used as a crash-recovery write-ahead log

    # --- Trending (recency-aware) ---
    trending_bucket_seconds: int = 60     # width of each time bucket
    trending_window_buckets: int = 60     # number of buckets kept in the sliding window
    trending_decay_lambda: float = 0.05   # exponential decay rate per bucket of age
    trending_top_n: int = 10
    trending_recompute_seconds: float = 5.0

    @property
    def redis_node_list(self) -> list[str]:
        return [n.strip() for n in self.redis_nodes.split(",") if n.strip()]


settings = Settings()
