"""Independent paper-only opportunity screening. No execution or network access."""
from dataclasses import dataclass
from math import isfinite

@dataclass(frozen=True)
class Pool:
    address: str
    liquidity_usd: float
    volume_24h_usd: float
    change_1h_pct: float
    sell_quote_verified: bool
    risk_verified: bool
    age_seconds: float

def screen(pool: Pool):
    values = (pool.liquidity_usd, pool.volume_24h_usd, pool.change_1h_pct, pool.age_seconds)
    if not pool.address or not all(isfinite(x) for x in values):
        return None
    if not pool.sell_quote_verified or not pool.risk_verified:
        return None
    if pool.liquidity_usd < 50000 or pool.volume_24h_usd < 10000 or not 0 <= pool.age_seconds <= 120:
        return None
    return {"address": pool.address, "score": min(pool.volume_24h_usd / pool.liquidity_usd, 5), "status": "research_only", "paper_only": True}

def rank(pools):
    candidates = {}
    for pool in pools:
        result = screen(pool)
        if result is not None:
            key = result["address"]
            if key not in candidates or result["score"] > candidates[key]["score"]:
                candidates[key] = result
    return sorted(candidates.values(), key=lambda x: (-x["score"], x["address"]))
