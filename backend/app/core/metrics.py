"""Lightweight in-process metrics for the performance report.

Tracks the numbers the assignment asks for: cache hit/miss, DB read/write counts,
batch write-reduction, and a latency sample buffer for p50/p95 of the suggest path.
Single-process counters are sufficient for this assignment's reporting needs.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field


@dataclass
class Counters:
    cache_hits: int = 0
    cache_misses: int = 0
    db_reads: int = 0
    db_writes: int = 0           # number of bulk_upsert calls (logical batch writes)
    submissions_received: int = 0  # individual /search submissions
    rows_written: int = 0          # distinct queries written across all batches
    batches_flushed: int = 0
    # Suggest latency samples in milliseconds (bounded ring buffer).
    suggest_latencies_ms: list[float] = field(default_factory=list)

    def record_latency(self, ms: float) -> None:
        buf = self.suggest_latencies_ms
        buf.append(ms)
        if len(buf) > 50_000:  # keep memory bounded
            del buf[: len(buf) - 50_000]

    def snapshot(self) -> dict:
        total = self.cache_hits + self.cache_misses
        hit_rate = (self.cache_hits / total) if total else 0.0
        write_reduction = (
            self.submissions_received / self.db_writes if self.db_writes else None
        )
        return {
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "cache_hit_rate": round(hit_rate, 4),
            "db_reads": self.db_reads,
            "db_writes": self.db_writes,
            "submissions_received": self.submissions_received,
            "rows_written": self.rows_written,
            "batches_flushed": self.batches_flushed,
            "write_reduction_ratio": round(write_reduction, 2) if write_reduction else None,
            "suggest_latency_ms": self._latency_stats(),
        }

    def _latency_stats(self) -> dict:
        buf = sorted(self.suggest_latencies_ms)
        if not buf:
            return {"samples": 0}
        return {
            "samples": len(buf),
            "p50": round(_percentile(buf, 50), 3),
            "p95": round(_percentile(buf, 95), 3),
            "p99": round(_percentile(buf, 99), 3),
            "max": round(buf[-1], 3),
        }


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = k - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


# Module-level singleton used across the app.
counters = Counters()
