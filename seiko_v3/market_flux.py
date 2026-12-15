"""Observations Kraken spot par demi-heure UTC. Lecture publique uniquement."""
from __future__ import annotations

import json
import math
import os
import statistics
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode
from urllib.request import urlopen

PAIRS = {"BTC": "XBTUSD", "ETH": "ETHUSD", "SOL": "SOLUSD"}
PERIOD, PAGE, MAX_PAGES = 1800, 1000, 16
# Per-asset soft deadline: an in-flight request may take up to its timeout.
# Normal windows still stop at the first page reaching the interval end.
PRINTS_BUDGET_SECONDS = 60
API = "https://api.kraken.com/0/public/"
SCHEMA = 1

def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()

def amount(value, *, zero=False):
    a = float(value)
    if isinstance(value, bool) or not math.isfinite(a) or not (a >= 0 if zero else a > 0):
        raise ValueError("invalid market value")
    return a

class Kraken:
    last = -10.0

    def __call__(self, path, **args):
        if path not in {"OHLC", "Trades"}:
            raise ValueError("only public observation endpoints")
        time.sleep(max(0, 1.05 - (time.monotonic() - self.last)))
        self.last = time.monotonic()
        with urlopen(API + path + "?" + urlencode(args), timeout=12) as response:
            payload = json.loads(response.read(4_000_000), parse_float=Decimal)
        if payload.get("error"):
            raise ValueError("Kraken returned an error")
        result = payload["result"]
        return next(v for k, v in result.items() if k != "last"), result["last"]

def volume(rows, start):
    # Kraken always includes the current / uncommitted last entry.
    by_t = {}
    for row in rows[:-1]:
        t = row[0]
        if type(t) is not int or t % PERIOD or t in by_t:
            raise ValueError("invalid OHLC time")
        if t <= start:
            by_t[t] = amount(row[5], zero=True) * amount(row[6], zero=True)
            if not math.isfinite(by_t[t]):
                raise ValueError("nonfinite notional")
    if start not in by_t:
        return {"status": "unavailable", "reason": "missing_closed_bar"}
    actual = by_t[start]
    past = [by_t[t] for t in range(start - PERIOD * 336, start, PERIOD) if t in by_t]
    result = {"status": "baseline_insufficient", "dollar_volume": round(actual, 2), "baseline_bars": len(past)}
    if len(past) >= 48:
        median = statistics.median(past)
        mad = statistics.median(abs(x - median) for x in past)
        robust_z = (actual - median) / (1.4826 * mad) if mad > 0 else None
        ratio = actual / median if median > 0 else None
        ratio = round(ratio, 4) if ratio is not None and math.isfinite(ratio) else None
        robust_z = round(robust_z, 4) if robust_z is not None and math.isfinite(robust_z) else None
        result.update(status="observed", baseline_median=round(median, 2), ratio=ratio,
                      robust_z=robust_z, unusual=bool(ratio is not None and ratio >= 2 and robust_z is not None and robust_z >= 3))
    return result

def prints(fetch, pair, start, end, cap=MAX_PAGES, *, clock=time.monotonic):
    cursor = start * 10**9
    seen = set()
    pages, largest, big, count = 0, None, 0, 0
    coverage_to, status, reason = start, "partial", "page_cap"
    previous_time = Decimal(start)
    deadline = clock() + PRINTS_BUDGET_SECONDS
    for _ in range(cap):
        # Never skip the initial page; only extend while the per-asset budget allows.
        # Every asset gets its own deadline so BTC cannot starve ETH or SOL.
        if pages and clock() >= deadline:
            reason = "time_budget"
            break
        try:
            rows, next_cursor = fetch("Trades", pair=pair, since=str(cursor), count=PAGE)
            next_cursor = int(next_cursor)
            if len(rows) > PAGE:
                raise ValueError("invalid page size")
            batch = []
            for row in rows:
                t = Decimal(str(row[2]))
                trade_id = row[6]
                if not t.is_finite() or t < start or t < previous_time or type(trade_id) is not int:
                    raise ValueError("invalid trade time or ID")
                previous_time = t
                notional = amount(row[0]) * amount(row[1])
                if not math.isfinite(notional):
                    raise ValueError("nonfinite notional")
                batch.append((t, trade_id, notional))
            pages += 1
        except (OSError, ValueError, TypeError, KeyError, IndexError, StopIteration, ArithmeticError):
            reason = "unavailable_or_invalid_page"
            status = "partial" if pages else "unavailable"
            break
        for t, trade_id, notional in batch:
            coverage_to = min(end, float(t))
            if t >= end:
                break
            if trade_id in seen:
                continue
            seen.add(trade_id)
            largest = max(largest or 0, notional)
            big += notional >= 100_000
            count += 1
        if coverage_to >= end or len(batch) < PAGE:
            coverage_to, status, reason = end, "observed", None
            break
        if next_cursor <= cursor:
            reason = "cursor_stalled"
            break
        cursor = next_cursor
    # Public summary only: no prints, addresses, identities or direction published.
    return {"status": status, "reason": reason, "page_count": pages,
            "coverage_to": utc(coverage_to), "observed_trades": count if pages else None,
            "large_prints_100k_usd": big if pages else None,
            "largest_print_usd": round(largest, 2) if largest is not None else None}

def observe(start, observed_at, fetch):
    data = {}
    for symbol, pair in PAIRS.items():
        try:
            rows, _ = fetch("OHLC", pair=pair, interval=30)
            vol = volume(rows, start)
        except (OSError, ValueError, TypeError, KeyError, IndexError, StopIteration, ArithmeticError):
            vol = {"status": "unavailable", "reason": "unavailable_or_invalid_ohlc"}
        data[symbol] = {"pair": pair, "volume": vol, "prints": prints(fetch, pair, start, start + PERIOD)}
    return {"schema": SCHEMA, "source": "Kraken Spot", "scope": "market_observation_only",
            "window_start": utc(start), "window_end": utc(start + PERIOD),
            "observed_at": utc(observed_at), "assets": data}

def atomic_json(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        json.dump(report, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        f.write("\n")
    os.replace(f.name, path)

def run(root, now, fetch=None, finished=None):
    end = int(now) // PERIOD * PERIOD
    start = end - PERIOD
    logs = root / "state" / "v3_flux"
    path = logs / f"{start}.json"
    latest = root / "docs" / "v3" / "flux-data.json"
    if path.exists():
        return False
    report = observe(start, now, fetch if fetch is not None else Kraken())
    report["collection_started_at"] = utc(now)
    report["collected_through"] = report["observed_at"] = utc(finished() if finished is not None else now)
    atomic_json(path, report)
    atomic_json(latest, report)
    return True

if __name__ == "__main__":
    changed = run(Path(__file__).resolve().parents[1], time.time(), finished=time.time)
    print("Kraken observation captured" if changed else "Slot already captured; nothing overwritten")
