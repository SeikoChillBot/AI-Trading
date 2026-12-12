"""Rebase-invariant fingerprints, without storing price or return series."""
from hashlib import sha256
from math import floor

N = 181
# A hash match means every ratio fell into the same 2.5 bp bucket.
# Shifted grids avoid false alarms from tiny float/rounding jitter near boundaries.
BUCKET = 0.00025
GRIDS = 64


def _fingerprints(window, quotes):
    return {asset: [
        sha256(",".join(str(floor((r - 1) / BUCKET + shift / GRIDS))
                        for r in ratios).encode()).hexdigest()
        for shift in range(GRIDS)]
        for asset, series in quotes.items()
        for ratios in [[ratio for i, d in enumerate(window) if i
                        for ratio in (series[d][0] / series[window[i - 1]][1],
                                      series[d][1] / series[d][0])]]}


def record(days, quotes):
    window = days[-N-1:]
    return {"start": window[0], "end": window[-1], "hashes": _fingerprints(window, quotes)}


def verify(prior, days, quotes):
    adjacent = [d for d in days if prior["start"] <= d <= prior["end"]]
    if not adjacent or adjacent[0] != prior["start"] or adjacent[-1] != prior["end"]:
        raise ValueError("Missing sealed overlapping market sessions")
    current = _fingerprints(adjacent, quotes)
    if set(current) != set(prior["hashes"]) or any(
            not any(x == y for x, y in zip(current[a], prior["hashes"][a])) for a in current):
        raise ValueError("Adjusted overlapping returns revised; frozen results preserved")
