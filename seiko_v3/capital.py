"""Isolated paper scenarios. No exchange client, selection or roster writes.

Run after V3 publication with python -m seiko_v3.capital. The public file is
also the ledger: preserve it in git. Never backfill an unobserved day.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D, ROUND_CEILING, ROUND_DOWN
from hashlib import sha256
import json
from pathlib import Path

from . import engine

DAY = timedelta(days=1)
CAPITALS = (20, 50, 100, 1000)
TRAIN = ("2026-05-15", "2026-09-11")  # before first reserved holdout
# Static USD spot snapshot, not historical rules or a promise of availability.
PAIRS = "https://api.kraken.com/0/public/AssetPairs?pair=XBTUSD,ETHUSD,SOLUSD"
MIN_UNITS = {"BTC": D(".00006"), "ETH": D(".002"), "SOL": D(".05")}
MIN_COST, LOT, QUOTE = D(".50"), D("1e-8"), D("1e-5")
POLICY = {
    "version": 1, "engine": engine.ENGINE_POLICY_VERSION,
    "capitals": list(CAPITALS), "model_cost": engine.DEFAULT_FEE,
    "snapshot": "2026-12-12T20:36:30Z", "pairs": PAIRS,
    "minimum": {k: str(v) for k, v in MIN_UNITS.items()},
    "cost_min": str(MIN_COST), "lot": str(LOT), "quote": str(QUOTE),
    "fees": "https://www.kraken.com/pro/fees", "train": list(TRAIN),
}


class Lots:
    """Conservative quantity and fee rounding on observed USD opens."""

    def __init__(self):
        self.refused_buy = self.refused_sell = 0
        self.locked = False

    @staticmethod
    def allowed(asset, units, price):
        return units >= MIN_UNITS[asset] and units * price >= MIN_COST

    def buy(self, asset, budget, price, fee):
        wallet, px, rate = map(lambda value: D(str(value)), (budget, price, fee))
        # Reserve a fee rounded up to quote precision before flooring the lot.
        reserve = (wallet * rate / (1 + rate)).quantize(QUOTE, ROUND_CEILING)
        units = ((wallet - reserve) / px).quantize(LOT, ROUND_DOWN)
        if not self.allowed(asset, units, px):
            self.refused_buy += 1
            return None
        gross = units * px
        charge = (gross * rate).quantize(QUOTE, ROUND_CEILING)
        if gross + charge > wallet:
            raise ArithmeticError("paper overspend")
        return float(units), float(gross), float(gross + charge)

    def sell(self, asset, units, price, fee):
        qty, px = D(str(units)), D(str(price))
        if not self.allowed(asset, qty, px):
            self.refused_sell += 1
            return None
        gross = qty * px
        return float(gross), float((gross * D(str(fee))).quantize(QUOTE, ROUND_CEILING))

    def mark(self, positions, closes, index):
        self.locked = any(
            not self.allowed(asset, D(str(p.units)), D(str(closes[asset][index])))
            for asset, p in positions.items()
        )


def scenario(spec, market, start, end, capital):
    """Same clock, assets, capital and lot rules for every comparison."""
    def run(policy, multiplier=1):
        lots = Lots()
        out = engine.evaluate(policy, market, start, end, engine.DEFAULT_FEE * multiplier,
                              capital, keep_curve=False, lot_model=lots)
        return out, lots

    net, lots = run(spec)
    stress, heavy = run(spec, 2)
    hold, passive = run({"family": "hold", "assets": spec["assets"]})
    # Cash is constant by construction. Do not equate an impossible Hold to Cash.
    hold_ok = not passive.refused_buy and not passive.locked
    return {
        "equity": net["end_equity"], "net": net["net_pct"], "fees": net["fees_paid"],
        "drawdown": net["max_drawdown_pct"], "trades": net["closed_trades"],
        "orders": net["filled_orders"], "blocked_buy": lots.refused_buy,
        "blocked_sell": lots.refused_sell, "locked": lots.locked,
        "stress": None if heavy.locked else stress["net_pct"],
        "stress_blocked": heavy.refused_buy + heavy.refused_sell,
        "hold": hold["net_pct"] if hold_ok else None, "cash": 0.0,
    }


def outcomes(spec, market, start, end):
    return {str(c): scenario(spec, market, start, end, c) for c in CAPITALS}


def seed(status, market):
    """Freeze a copy of every original active strategy, never a set of winners."""
    robots = []
    for robot in status["robots"]:
        if robot["status"] == "archived":
            continue
        if (robot["engine_policy_version"] != POLICY["engine"]
                or robot["historical"]["holdout"]["strategy"]["start"] <= TRAIN[1]):
            raise ValueError("policy mismatch or holdout overlap")
        spec = engine.validate_spec(robot["spec"])
        robots.append({"id": robot["id"], "spec": spec,
                       "train": outcomes(spec, market, *TRAIN),
                       "latest": None, "weeks": []})
    if not robots or len({r["id"] for r in robots}) != len(robots):
        raise ValueError("empty or duplicate cohort")
    return {"paper_only": True, "real_orders": False, "selection": False,
            "policy": deepcopy(POLICY), "robots": robots, "start": None,
            "observations": [], "as_of": None}


def week(previous, current):
    """Boundary-to-boundary returns, not differences of cumulative percentages."""
    def relative(key):
        a = previous[key] if previous else 0
        b = current[key]
        if a is None or b is None or a <= -100:
            return None
        return round(100 * (b - a) / (100 + a), 8)

    blocked = current["locked"] or bool(previous and previous["locked"])
    return {"net": None if blocked else relative("net"), "hold": relative("hold"),
            "stress": relative("stress"), "cash": 0.0,
            "orders": current["orders"] - (previous["orders"] if previous else 0)}


def digest(payload):
    raw = json.dumps(payload, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return sha256(raw.encode()).hexdigest()


def advance(ledger, bars, today):
    """UTC dates only. Commit one new closed day or refuse the entire update."""
    if ledger["policy"] != POLICY or ledger["real_orders"] or not ledger["paper_only"]:
        raise ValueError("paper policy changed")
    day = today - DAY
    if any(rows[-1][0] != day.isoformat() for rows in bars.values()):
        raise ValueError("require yesterday's closed bars, no future or stale data")
    market = engine.MarketData(bars)
    state = deepcopy(ledger)
    if not state["start"]:
        # Even today's open predates activation. Start at the next UTC open.
        state["start"] = (today + DAY).isoformat()
        state["anchor"] = {"day": day.isoformat(), "bars": digest(bars)}
        state["spec_hash"] = digest([(r["id"], r["spec"]) for r in state["robots"]])
        return state
    if digest([(r["id"], r["spec"]) for r in state["robots"]]) != state["spec_hash"]:
        raise ValueError("frozen specifications changed")
    start = date.fromisoformat(state["start"])
    entries = state["observations"]
    prior = entries[-1] if entries else state["anchor"]
    last = prior["day"]
    if day.isoformat() < last or last not in market.index:
        raise ValueError("time reversal or truncated bars")
    prefix = {a: rows[:market.index[last] + 1] for a, rows in bars.items()}
    if digest(prefix) != prior["bars"]:
        raise ValueError("revised bars")
    if day.isoformat() == last:
        return state
    if day < start:
        state["anchor"] = {"day": day.isoformat(), "bars": digest(bars)}
        return state
    if day != start + DAY * len(entries):
        raise ValueError("missing observation; no synthetic catch-up")

    monday = day - 6 * DAY
    month_start = day.replace(day=1)
    month_closed = (day + DAY).month != day.month
    for robot in state["robots"]:
        if entries and outcomes(robot["spec"], market, start.isoformat(), last) != robot["latest"]:
            raise ValueError("previous paper result changed")
        now = outcomes(robot["spec"], market, start.isoformat(), day.isoformat())
        robot["latest"] = now
        if day.weekday() == 6:
            base = robot.get("sunday")
            if monday >= start:
                if monday != start and not base:
                    raise ValueError("missing Sunday baseline")
                returns = {c: week(base[c] if base else None, v) for c, v in now.items()}
                robot["weeks"].append({"end": day.isoformat(), "returns": returns})
            robot["sunday"] = now
        if month_closed:
            # Record only prospectively observed month boundaries. A partial first
            # month is a baseline for the next month, never a monthly result.
            # Older ledgers may lack this new snapshot: do not reconstruct it.
            base = robot.get("month_end")
            previous_end = (month_start - DAY).isoformat()
            if month_start >= start and (month_start == start or (
                    base and base["end"] == previous_end)):
                returns = {c: week(base["metrics"][c] if month_start != start else None, v)
                           for c, v in now.items()}
                robot.setdefault("months", []).append({"end": day.isoformat(), "returns": returns})
            robot["month_end"] = {"end": day.isoformat(), "metrics": now}
    state["as_of"] = day.isoformat()
    entries.append({"day": state["as_of"], "bars": digest(bars),
                    "results": digest([r["latest"] for r in state["robots"]])})
    return state


def main():
    directory = Path("docs/v3")
    path = directory / "capital.json"
    today = datetime.now(timezone.utc).date()
    bars = json.loads(Path("state/seiko_v3/bars.json").read_text(encoding="utf-8"))
    status = json.loads((directory / "status.json").read_text(encoding="utf-8"))
    if (status["as_of"] != (today - DAY).isoformat()
            or not status["paper_only"] or status["real_orders"]):
        raise ValueError("no fresh paper publication")
    # Require the committed seed; accidental deletion must not reset the clock.
    ledger = json.loads(path.read_text(encoding="utf-8"))
    updated = advance(ledger, bars, today)
    if updated != ledger:
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(updated, separators=(",", ":"), allow_nan=False) + "\n",
                        encoding="utf-8")
        temp.replace(path)
    print("capital: paper only,", len(updated["observations"]), "closed days")


if __name__ == "__main__":
    main()
