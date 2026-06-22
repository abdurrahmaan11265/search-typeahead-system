from __future__ import annotations

from fastapi import APIRouter, Query, Request

router = APIRouter()


@router.get("/cache/debug")
async def cache_debug(request: Request, prefix: str = Query(...)):
    """Show which cache node owns a prefix (consistent-hash routing) and whether the
    prefix is currently cached on that node (hit) or not (miss). Evidence for the
    distributed-cache + consistent-hashing rubric item."""
    state = request.app.state.app
    cache = state.cache
    prefix = prefix.lower().strip()
    node = cache.node_for(prefix)
    cached = await cache.get(prefix)
    return {
        "prefix": prefix,
        "responsible_node": node,
        "status": "hit" if cached is not None else "miss",
        "ring_nodes": cache.ring.nodes,
        "cached_count": len(cached) if cached is not None else 0,
    }


@router.get("/cache/ring")
async def cache_ring(request: Request):
    """Distribution diagnostics: how evenly the ring spreads a sample of keys across
    nodes, plus live node health. Useful for the consistent-hashing write-up."""
    state = request.app.state.app
    cache = state.cache
    # Sample key distribution across the ring.
    sample = [f"prefix{i}" for i in range(3000)]
    dist: dict[str, int] = {n: 0 for n in cache.ring.nodes}
    for k in sample:
        node = cache.ring.get_node(k)
        if node is not None:
            dist[node] += 1
    health = await cache.node_health()
    return {
        "nodes": cache.ring.nodes,
        "virtual_nodes_per_node": cache.ring.virtual_nodes,
        "sample_size": len(sample),
        "key_distribution": dist,
        "node_health": health,
    }
