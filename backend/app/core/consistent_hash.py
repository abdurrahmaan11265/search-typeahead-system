"""A consistent-hash ring with virtual nodes.

Why consistent hashing: when a cache node is added/removed, only ~1/N of keys move
instead of remapping everything (which a plain `hash(key) % N` would do). Virtual nodes
(many ring positions per physical node) smooth out the otherwise uneven key distribution.

The ring is pure/stateless w.r.t. Redis — it only decides *which* node owns a key.
"""
from __future__ import annotations

import bisect
import hashlib


def _hash(value: str) -> int:
    """Stable 128-bit hash as an int (md5 is fine here — not used for security)."""
    return int.from_bytes(hashlib.md5(value.encode("utf-8")).digest(), "big")


class ConsistentHashRing:
    def __init__(self, nodes: list[str] | None = None, virtual_nodes: int = 150):
        self.virtual_nodes = virtual_nodes
        self._ring: dict[int, str] = {}      # ring position -> physical node id
        self._sorted_positions: list[int] = []
        self._nodes: set[str] = set()
        for node in nodes or []:
            self.add_node(node)

    def _vnode_key(self, node: str, i: int) -> str:
        return f"{node}#{i}"

    def add_node(self, node: str) -> None:
        if node in self._nodes:
            return
        self._nodes.add(node)
        for i in range(self.virtual_nodes):
            pos = _hash(self._vnode_key(node, i))
            self._ring[pos] = node
        self._sorted_positions = sorted(self._ring.keys())

    def remove_node(self, node: str) -> None:
        if node not in self._nodes:
            return
        self._nodes.discard(node)
        for i in range(self.virtual_nodes):
            pos = _hash(self._vnode_key(node, i))
            self._ring.pop(pos, None)
        self._sorted_positions = sorted(self._ring.keys())

    def get_node(self, key: str) -> str | None:
        """Return the physical node responsible for `key`: the first vnode clockwise
        from the key's hash position on the ring (wrapping around)."""
        if not self._sorted_positions:
            return None
        pos = _hash(key)
        idx = bisect.bisect(self._sorted_positions, pos)
        if idx == len(self._sorted_positions):
            idx = 0  # wrap around the ring
        return self._ring[self._sorted_positions[idx]]

    @property
    def nodes(self) -> list[str]:
        return sorted(self._nodes)
