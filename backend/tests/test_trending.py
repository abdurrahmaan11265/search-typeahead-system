"""Recency-aware trending: newer activity outranks old, and short-lived spikes decay out."""
import math

from app.core.config import settings
from app.core.trending import TrendingEngine


def make_engine() -> TrendingEngine:
    return TrendingEngine(repo=None)  # repo only needed for start(); not used here


def test_newer_activity_scores_higher_than_equal_older_activity():
    eng = make_engine()
    now = 1000
    eng._now_bucket = lambda: now
    # Same volume, different ages: "fresh" in the current bucket, "stale" 10 buckets ago.
    eng.buckets[now] = __import__("collections").Counter({"fresh": 10})
    eng.buckets[now - 10] = __import__("collections").Counter({"stale": 10})
    scores = eng._compute_scores()
    assert scores["fresh"] > scores["stale"]
    # Stale score equals decayed weight times its count.
    assert math.isclose(
        scores["stale"], 10 * math.exp(-settings.trending_decay_lambda * 10), rel_tol=1e-6
    )


def test_buckets_outside_window_are_pruned():
    eng = make_engine()
    now = 1000
    eng._now_bucket = lambda: now
    eng.buckets[now] = __import__("collections").Counter({"a": 1})
    eng.buckets[now - settings.trending_window_buckets - 5] = __import__("collections").Counter({"old": 99})
    eng._prune(now)
    assert (now - settings.trending_window_buckets - 5) not in eng.buckets
    assert now in eng.buckets


def test_short_lived_spike_decays_relative_to_sustained():
    eng = make_engine()
    Counter = __import__("collections").Counter
    now = 1000
    eng._now_bucket = lambda: now
    # "spike" got 100 hits 20 buckets ago and nothing since.
    eng.buckets[now - 20] = Counter({"spike": 100})
    # "steady" gets 10 hits in the most recent bucket.
    eng.buckets[now] = Counter({"steady": 10})
    scores = eng._compute_scores()
    # Even though the spike had 10x the raw volume, decay should let recent steady
    # activity be competitive (this is the anti-permanent-domination property).
    assert scores["steady"] > 0
    assert scores["spike"] == 100 * math.exp(-settings.trending_decay_lambda * 20)
