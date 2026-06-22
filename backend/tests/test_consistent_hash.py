"""Consistent-hash ring properties: even distribution + minimal remapping on change."""
from app.core.consistent_hash import ConsistentHashRing


def test_distribution_is_reasonably_even():
    nodes = ["a", "b", "c"]
    ring = ConsistentHashRing(nodes, virtual_nodes=200)
    counts = {n: 0 for n in nodes}
    n_keys = 30_000
    for i in range(n_keys):
        counts[ring.get_node(f"key-{i}")] += 1
    expected = n_keys / len(nodes)
    # Each node should be within 15% of the even share with enough virtual nodes.
    for n in nodes:
        assert abs(counts[n] - expected) / expected < 0.15, counts


def test_removing_node_remaps_only_its_keys():
    nodes = ["a", "b", "c", "d"]
    ring = ConsistentHashRing(nodes, virtual_nodes=200)
    keys = [f"key-{i}" for i in range(20_000)]
    before = {k: ring.get_node(k) for k in keys}

    ring.remove_node("c")
    after = {k: ring.get_node(k) for k in keys}

    moved = [k for k in keys if before[k] != after[k]]
    # Only keys that lived on 'c' should move; everything else stays put.
    assert all(before[k] == "c" for k in moved)
    # Roughly 1/N of keys move (the share that was on 'c'), not all of them.
    frac = len(moved) / len(keys)
    assert 0.15 < frac < 0.35, frac


def test_get_node_is_deterministic_and_wraps():
    ring = ConsistentHashRing(["x", "y"], virtual_nodes=50)
    assert ring.get_node("same") == ring.get_node("same")
    assert ring.get_node("anything") in {"x", "y"}


def test_empty_ring_returns_none():
    assert ConsistentHashRing([]).get_node("k") is None
