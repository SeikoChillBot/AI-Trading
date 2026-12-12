"""Independent long-only US equity/ETF simulations; no order client."""
from hashlib import sha256
import json
from math import sqrt
from statistics import mean, stdev
from random import Random

CAPITAL = 1_000.0
MIN_TICKET = 20.0
COST_RATE = .009
COST_FLOOR = 1.0
OOS = 90
MIN_DAYS, MIN_TRADES, STREAK, POLICY = 120, 12, 14, 1
RULES = (
    ("SPY", "trend", 50), ("QQQ", "momentum", 30), ("IWM", "breakout", 40),
    ("XLF", "trend", 60), ("AAPL", "breakout", 35), ("MSFT", "momentum", 45),
)


def roster():
    return [{"id": "eq-" + sha256(f"{POLICY}/{symbol}/{rule}/{n}".encode()).hexdigest()[:14],
             "asset": symbol, "family": rule, "lookback": n, "policy": POLICY}
            for symbol, rule, n in RULES]


def initial():
    return {"cash": CAPITAL, "value": 0.0, "age": 0, "peak": CAPITAL, "dd": 0.0,
            "basis": 0.0, "wins": 0, "losses": 0, "gain": 0.0, "loss": 0.0,
            "orders": 0, "roundtrips": 0, "fees": 0.0, "stopped": False}


def _fee(notional, multiplier):
    return min(notional, multiplier * max(COST_FLOOR, notional * COST_RATE))


def _buy_budget(budget, multiplier):
    return min(budget / (1 + multiplier * COST_RATE), budget - multiplier * COST_FLOOR)


def _want(spec, previous_closes):
    n = spec["lookback"]
    if len(previous_closes) < n + 1:
        return False
    tail = previous_closes[-n-1:]
    p = tail[-1]
    if spec["family"] == "trend":
        return p > mean(tail[:-1]) * 1.005
    if spec["family"] == "momentum":
        return p > tail[0] * 1.035
    return p > max(tail[:-1]) * 1.001


def step(book, spec, previous_closes, prev_close, open_, close, multiplier=1, mode="strategy"):
    """Next core opening only. Dollar-value state sidesteps later adjuster rebasing."""
    b = dict(book)
    b["session_counter"] = b.get("session_counter", 0) + 1
    b["value"] *= open_ / prev_close
    open_equity = b["cash"] + b["value"]
    if mode == "strategy" and (open_equity <= .90 * b["peak"] or b["dd"] >= .10):
        b["stopped"] = True
    want = ((not b["orders"]) if mode == "hold" else
            _want(spec, previous_closes) and not b["stopped"] and b["age"] < 45)
    # Enter at most weekly (counted by session), but a failed signal/gap stop
    # can close immediately. A stopped strategy never opens again.
    if mode == "strategy" and b["value"] and not want:
        fee = _fee(b["value"], multiplier)
        realized = b["value"] - fee - b["basis"]
        b["cash"] += b["value"] - fee
        b["roundtrips"] += 1
        b["wins"] += realized > 0
        b["losses"] += realized < 0
        b["gain"] += max(0.0, realized)
        b["loss"] += max(0.0, -realized)
        b["fees"] += fee
        b["orders"] += 1
        b["basis"], b["value"], b["age"] = 0.0, 0.0, 0
    elif (mode in ("strategy", "hold") and want and not b["value"]
          and (mode == "hold" or b["session_counter"] % 5 == 1)):
        budget = b["cash"]
        if mode == "strategy":
            volatility = _volatility(previous_closes)
            budget = min(budget, open_equity * (.20 if volatility >= .30 else .35))
        notional = _buy_budget(budget, multiplier)
        if notional >= MIN_TICKET:
            fee = _fee(notional, multiplier)
            b["basis"] = notional + fee
            b["cash"] -= b["basis"]
            b["value"] = notional
            b["orders"] += 1
            b["fees"] += fee
    b["value"] *= close / open_
    if b["value"]:
        b["age"] += 1
    return mark(b, multiplier)


def mark(book, multiplier=1):
    b = dict(book)
    net = b["cash"] + b["value"] - _fee(b["value"], multiplier)
    b["peak"] = max(b["peak"], net)
    b["dd"] = max(b["dd"], 1 - net / b["peak"])
    b["net"] = net
    return b


def _volatility(closes):
    x = closes[-21:]
    return sqrt(252) * stdev([b / a - 1 for a, b in zip(x, x[1:])]) if len(x) >= 3 else 0.0


def _daily(equity):
    return [b / a - 1 for a, b in zip([CAPITAL, *equity[:-1]], equity)]


def _lcb(returns):
    """Fixed-seed block bootstrap; conservative across six hypotheses/two references."""
    n = len(returns)
    rng = Random(621702)
    estimates = []
    for _ in range(999):
        sample = []
        while len(sample) < n:
            j = rng.randrange(n)
            sample.extend(returns[(j + k) % n] for k in range(10))
        estimates.append(mean(sample[:n]))
    return sorted(estimates)[3]


def metrics(books):
    b = books["strategy"]
    net = lambda k: round(100 * (books[k].get("net", CAPITAL) / CAPITAL - 1), 8)
    return {"net_pct": net("strategy"), "stress_pct": net("stress"), "hold_pct": net("hold"),
            "cash_pct": 0.0, "drawdown_pct": round(100 * b["dd"], 8),
            "stress_drawdown_pct": round(100 * books["stress"]["dd"], 8),
            "stress_stopped": books["stress"]["stopped"],
            "closed_trades": b["roundtrips"], "orders": b["orders"], "fees_usd": round(b["fees"], 4),
            "profit_factor": b["gain"] / b["loss"] if b["loss"] else None,
            "wins": b["wins"], "losses": b["losses"], "stopped": b["stopped"],
            "equity_usd": round(b.get("net", CAPITAL), 8)}


def vacant():
    return {k: initial() for k in ("strategy", "stress", "hold")}


def advance(books, spec, points, index, lookback_closes):
    previous, (op, cl) = points[index - 1][1], points[index]
    return {"strategy": step(books["strategy"], spec, lookback_closes, previous, op, cl),
            "stress": step(books["stress"], spec, lookback_closes, previous, op, cl, 2),
            "hold": step(books["hold"], spec, lookback_closes, previous, op, cl, mode="hold")}


def score_window(spec, points, start, end):
    books = vacant()
    for i in range(start, end):
        closes = [row[1] for row in points[:i]]
        books = advance(books, spec, points, i, closes)
    return metrics(books)


def historical(spec, days, quotes):
    """Fixed policy: four older folds followed by a once-only 90-session holdout."""
    points = [quotes[day] for day in days]
    end = len(days)
    first, hold = 181, end - OOS
    if hold - first < 120:
        raise ValueError("Not enough data for four folds and untouched holdout")
    cuts = [first + (hold - first) * n // 4 for n in range(5)]
    folds = [score_window(spec, points, a, b) for a, b in zip(cuts, cuts[1:])]
    h = score_window(spec, points, hold, end)
    ok = (all(m["stress_pct"] > 0 and max(m["drawdown_pct"], m["stress_drawdown_pct"]) <= 10
                  and not m["stopped"] and not m["stress_stopped"] for m in folds)
          and sum(m["net_pct"] > m["hold_pct"] for m in folds) >= 3
          and sum(m["closed_trades"] for m in folds) >= 5
          and h["net_pct"] > max(0, h["hold_pct"]) and h["stress_pct"] > 0
          and h["closed_trades"] >= 3 and max(h["drawdown_pct"], h["stress_drawdown_pct"]) <= 10
          and not h["stopped"] and not h["stress_stopped"])
    return {"passed": ok, "folds": folds, "holdout": h,
            "holdout_start": days[hold], "historical_end": days[-1]}


def qualifies(m, history, gaps):
    if (gaps or len(history) < MIN_DAYS or m["closed_trades"] < MIN_TRADES
            or m["net_pct"] < 2 or m["net_pct"] <= max(0, m["hold_pct"])
            or m["stress_pct"] <= 0 or max(m["drawdown_pct"], m["stress_drawdown_pct"]) > 10
            or m["stopped"] or m["stress_stopped"]
            or not (m["profit_factor"] is not None and m["profit_factor"] > 1.5
                    or m["losses"] == 0 and m["wins"] >= MIN_TRADES)):
        return False
    r = _daily([x["equity_usd"] for x in history])
    h = _daily([CAPITAL * (1 + x["hold_pct"] / 100) for x in history])
    sigma = stdev(r)
    return bool(sigma > 0 and sqrt(252) * mean(r) / sigma > 1 and _lcb(r) > 0
                and _lcb([a - b for a, b in zip(r, h)]) > 0)
