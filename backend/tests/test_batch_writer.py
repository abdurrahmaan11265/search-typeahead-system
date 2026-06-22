"""Batch writer: many submissions collapse into few aggregated DB writes, and the WAL
gives crash recovery."""
import pytest

from app.core import metrics
from app.core.batch_writer import BatchWriter
from app.core.config import settings


class FakeRepo:
    def __init__(self):
        self.upserts: list[dict] = []

    async def bulk_upsert(self, counts: dict) -> int:
        self.upserts.append(dict(counts))
        return len(counts)


class FakeCache:
    def __init__(self):
        self.invalidated: list[str] = []

    async def invalidate(self, prefix: str) -> None:
        self.invalidated.append(prefix)


class FakeRedis:
    """Minimal in-memory stand-in for the Redis list used as the WAL."""
    def __init__(self):
        self.store: dict[str, list] = {}

    async def rpush(self, key, val):
        self.store.setdefault(key, []).append(val)

    async def llen(self, key):
        return len(self.store.get(key, []))

    async def lrange(self, key, start, end):
        lst = self.store.get(key, [])
        if end == -1:
            end = len(lst) - 1
        return lst[start : end + 1]

    async def ltrim(self, key, start, end):
        lst = self.store.get(key, [])
        if end == -1:
            end = len(lst) - 1
        self.store[key] = lst[start : end + 1]


@pytest.fixture(autouse=True)
def reset_metrics():
    metrics.counters.__init__()
    yield


async def test_aggregation_reduces_writes():
    repo, cache, wal = FakeRepo(), FakeCache(), FakeRedis()
    bw = BatchWriter(repo, cache, wal)

    # 100 submissions across only 2 distinct queries.
    for _ in range(60):
        await bw.record("apple")
    for _ in range(40):
        await bw.record("banana")

    await bw.flush()

    # One flush -> one bulk_upsert call (one logical DB write), not 100.
    assert len(repo.upserts) == 1
    assert repo.upserts[0] == {"apple": 60, "banana": 40}
    assert metrics.counters.submissions_received == 100
    # 100 submissions reduced to a single bulk write = 100x write reduction.
    assert len(repo.upserts) == 1


async def test_flush_trims_wal_after_persist():
    repo, cache, wal = FakeRepo(), FakeCache(), FakeRedis()
    bw = BatchWriter(repo, cache, wal)
    for _ in range(5):
        await bw.record("x")
    assert await wal.llen(settings.wal_key) == 5
    await bw.flush()
    # WAL drained after the batch is durably persisted.
    assert await wal.llen(settings.wal_key) == 0


async def test_recover_from_wal_repopulates_buffer():
    repo, cache, wal = FakeRepo(), FakeCache(), FakeRedis()
    # Simulate a crash: WAL has entries but buffer is empty (fresh process).
    wal.store[settings.wal_key] = ["apple", "apple", "banana"]
    bw = BatchWriter(repo, cache, wal)
    await bw._recover_from_wal()
    await bw.flush()
    assert repo.upserts[0] == {"apple": 2, "banana": 1}


async def test_size_trigger_flushes_automatically(monkeypatch):
    monkeypatch.setattr(settings, "batch_size", 3)
    repo, cache, wal = FakeRepo(), FakeCache(), FakeRedis()
    bw = BatchWriter(repo, cache, wal)
    for q in ["a", "b", "c"]:  # 3 distinct -> hits batch_size -> auto flush
        await bw.record(q)
    assert len(repo.upserts) == 1
