"""Generate a realistic synthetic dataset of (query, count) rows.

Counts follow a Zipf-like distribution (a few very popular queries, a long tail), which
makes top-N sorting and trending behave the way they would on real traffic. Queries are
built from common e-commerce / search vocabulary so prefixes share branches like a real
typeahead tree.

Usage:
    python -m app.ingest.gen_dataset --rows 150000 --out data/queries.csv
"""
from __future__ import annotations

import argparse
import csv
import itertools
import os
import random

BRANDS = [
    "apple", "samsung", "sony", "lg", "dell", "hp", "lenovo", "asus", "acer", "nokia",
    "google", "amazon", "microsoft", "xiaomi", "oneplus", "bose", "jbl", "canon", "nikon",
    "intel", "amd", "nvidia", "logitech", "razer", "corsair", "ikea", "nike", "adidas",
    "puma", "philips", "panasonic", "toshiba", "huawei", "oppo", "vivo", "realme",
]
PRODUCTS = [
    "iphone", "galaxy", "macbook", "laptop", "headphones", "earbuds", "monitor", "keyboard",
    "mouse", "charger", "cable", "adapter", "speaker", "smartwatch", "tablet", "camera",
    "lens", "tv", "soundbar", "router", "ssd", "hard drive", "graphics card", "processor",
    "ram", "power bank", "phone case", "screen protector", "tripod", "drone", "printer",
    "shoes", "running shoes", "backpack", "office chair", "standing desk", "water bottle",
    "coffee maker", "air fryer", "vacuum cleaner", "microwave",
]
MODIFIERS = [
    "", "pro", "max", "ultra", "mini", "plus", "lite", "2024", "2025", "case", "cover",
    "wireless", "bluetooth", "usb c", "review", "price", "deals", "cheap", "best", "4k",
    "gaming", "portable", "fast charging", "noise cancelling", "refurbished",
]


def _zipf_count(rank: int, n: int, s: float = 1.07) -> int:
    """Count for the item at `rank` (1-based) in a Zipf distribution.
    Scaled so the most popular query is in the ~1,000,000 range (matches the spec's
    example format) and the tail bottoms out at a small positive integer."""
    base = 1_200_000 / (rank ** s)
    return max(1, int(base))


def generate(rows: int, seed: int = 42):
    rng = random.Random(seed)
    # Build a large pool of distinct, plausible queries from increasingly specific
    # combinations. The two-modifier space alone is large enough (>500k) that we never
    # need numeric padding for the assignment's >=100k requirement.
    combos = []
    for brand, product in itertools.product(BRANDS, PRODUCTS):
        combos.append(f"{brand} {product}")
    for product, mod in itertools.product(PRODUCTS, MODIFIERS):
        combos.append(f"{product} {mod}".strip())
    for brand, product, mod in itertools.product(BRANDS, PRODUCTS, MODIFIERS):
        combos.append(f"{brand} {product} {mod}".strip())
    # brand + product + two distinct modifiers, e.g. "apple iphone pro wireless".
    # This space is ~800k; we stop early once we comfortably exceed `rows`.
    target_pool = max(rows * 2, 1)
    mods = [m for m in MODIFIERS if m]
    done = False
    for brand, product in itertools.product(BRANDS, PRODUCTS):
        for m1, m2 in itertools.permutations(mods, 2):
            combos.append(f"{brand} {product} {m1} {m2}")
            if len(combos) >= target_pool:
                done = True
                break
        if done:
            break

    # Deduplicate (preserving insertion), shuffle, then take what we need.
    combos = list(dict.fromkeys(c for c in combos if c))
    rng.shuffle(combos)

    if len(combos) < rows:
        # Safety net only; with the vocabulary above this branch is not hit at 150k.
        extra_needed = rows - len(combos)
        for i in range(extra_needed):
            base = combos[i % len(combos)]
            combos.append(f"{base} edition {i}")

    chosen = combos[:rows]
    # Assign Zipf counts by a random rank permutation so popularity isn't alphabetical.
    ranks = list(range(1, rows + 1))
    rng.shuffle(ranks)
    for query, rank in zip(chosen, ranks):
        yield query, _zipf_count(rank, rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=150_000)
    ap.add_argument("--out", default="data/queries.csv")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    written = 0
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["query", "count"])
        for query, count in generate(args.rows, args.seed):
            w.writerow([query, count])
            written += 1
    print(f"Wrote {written} rows to {args.out}")


if __name__ == "__main__":
    main()
