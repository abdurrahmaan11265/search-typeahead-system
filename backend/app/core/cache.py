"""Distributed cache for typeahead suggestions.

Layout:
- One Redis client per logical node (independent Redis servers).
- A consistent-hash ring maps a *prefix* -> the node that owns its cached top-10.
- Value stored is the JSON-encoded top-10 suggestion list; key is the prefix.

Failure semantics (rubric): the cache is purely derived from Postgres. If a node is
unreachable or removed, we treat its keys as misses and recompute from the primary
store. No primary data is ever lost by losing a cache node.
"""
from __future__ import annotations

import json

import redis.asyncio as redis

from app.core.config import settings
from app.core.consistent_hash import ConsistentHashRing


class DistributedCache:
    def __init__(self, node_urls: list[str], virtual_nodes: int, ttl: int):
        self.ttl = ttl
        self.ring = ConsistentHashRing(node_urls, virtual_nodes=virtual_nodes)
        self._clients: dict[str, redis.Redis] = {
            url: redis.from_url(url, decode_responses=True) for url in node_urls
        }

    async def close(self) -> None:
        for client in self._clients.values():
            await client.aclose()

    def node_for(self, prefix: str) -> str | None:
        return self.ring.get_node(prefix)

    def _key(self, prefix: str) -> str:
        return f"suggest:{prefix}"

    async def get(self, prefix: str) -> list[dict] | None:
        node = self.ring.get_node(prefix)
        if node is None:
            return None
        try:
            raw = await self._clients[node].get(self._key(prefix))
        except Exception:
            # Node down -> behave as a miss; caller recomputes from Postgres.
            return None
        if raw is None:
            return None
        return json.loads(raw)

    async def set(self, prefix: str, suggestions: list[dict]) -> None:
        node = self.ring.get_node(prefix)
        if node is None:
            return
        try:
            await self._clients[node].set(
                self._key(prefix), json.dumps(suggestions), ex=self.ttl
            )
        except Exception:
            pass  # cache write failures are non-fatal

    async def invalidate(self, prefix: str) -> None:
        node = self.ring.get_node(prefix)
        if node is None:
            return
        try:
            await self._clients[node].delete(self._key(prefix))
        except Exception:
            pass

    async def node_health(self) -> dict[str, bool]:
        health = {}
        for url, client in self._clients.items():
            try:
                health[url] = await client.ping()
            except Exception:
                health[url] = False
        return health

    def client_for_node(self, node: str) -> redis.Redis:
        return self._clients[node]
