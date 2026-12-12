"""Deterministic, long-only daily simulation. No I/O, credentials or order execution.

Data: synchronized *closed* UTC daily Kraken bars in Project Alpha's shape,
{asset: [[ISO date, open, close], ...]}. Close(t-1) is the last datum a strategy
can see when it fills at Open(t). Bounds are inclusive dates; each replay starts
flat with a new independent paper balance. MarketData can be reused across runs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite, sqrt
from random import Random
from statistics import mean, pstdev, stdev
from typing import Mapping, Sequence

ASSETS = frozenset({"BTC", "ETH", "SOL"})
FAMILIES = frozenset({
    "trend", "momentum", "breakout", "mean_reversion", "rsi_reversal",
    "volatility_gate", "rotation", "ensemble", "hold", "cash", "ema_trend", "dual_confirmation",
})
ENGINE_POLICY_VERSION = 1
# 0.8% taker + conservative modeled 0.05% slippage and 0.05% half-spread per side.
DEFAULT_FEE = 0.009
DEFAULT_INITIAL = 1000.0
DRAWDOWN_LIMIT = 0.10
MIN_FORWARD_DAYS = 120
MIN_FORWARD_TRADES = 12
MIN_FORWARD_NET_PCT = 2.0
CONFIRMATIONS = frozenset({
    "rsi_oversold", "rsi_strength", "ema_uptrend", "quiet_volatility",
    "active_volatility", "positive_momentum",
})
MAX_LOOKBACK = 180
EPSILON = 1e-10
RISK_MULTIPLIER = {
    "bullish": 1.0, "range": 0.75, "bearish": 0.40, "high_volatility": 0.20,
    "warmup": 0.0,
}


def _day(value: str) -> date:
    if type(value) is not str:
        raise ValueError("la date doit être une chaîne ISO AAAA-MM-JJ")
    try:
        result = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("date ISO invalide") from exc
    if result.isoformat() != value:
        raise ValueError("date ISO non canonique")
    return result


def _number(value, low, high, name):
    if type(value) not in (int, float) or not low <= value <= high or not isfinite(value):
        raise ValueError(f"{name} hors limites")
    return float(value)


def _integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} hors limites")
    return value


def validate_spec(spec: Mapping, *, _component: bool = False) -> dict:
    """Return bounded, canonical JSON data; no arbitrary script or extra keys."""
    if not isinstance(spec, Mapping):
        raise ValueError("stratégie invalide")
    names = {
        "family", "assets", "lookback", "threshold", "rebalance_days",
        "max_allocation", "max_hold_days", "components", "confirmations",
    }
    if set(spec) - names:
        raise ValueError("paramètres de stratégie non reconnus")
    family = spec.get("family")
    if type(family) is not str or family not in FAMILIES:
        raise ValueError("famille non prise en charge")
    if _component and family in {"ensemble", "cash", "hold", "rotation"}:
        raise ValueError("composant d'ensemble non admis")
    assets = spec.get("assets")
    if (type(assets) not in (list, tuple) or not 1 <= len(assets) <= len(ASSETS)
            or any(type(a) is not str or a not in ASSETS for a in assets)
            or len(set(assets)) != len(assets)):
        raise ValueError("actifs inconnus, manquants ou répétés")
    result = {
        "family": family,
        "assets": sorted(assets),
        "lookback": _integer(spec.get("lookback", 20), 3, MAX_LOOKBACK, "lookback"),
        "threshold": _number(spec.get("threshold", 0.01), 0, 0.2, "threshold"),
        "rebalance_days": _integer(spec.get("rebalance_days", 3), 1, 14, "rebalance_days"),
        "max_allocation": _number(spec.get("max_allocation", 0.5), 0.05, 0.5, "max_allocation"),
        "max_hold_days": _integer(spec.get("max_hold_days", 60), 1, 180, "max_hold_days"),
    }
    confirmations = spec.get("confirmations", [])
    if (type(confirmations) not in (list, tuple) or len(confirmations) > 3
            or any(type(c) is not str or c not in CONFIRMATIONS for c in confirmations)
            or len(set(confirmations)) != len(confirmations)):
        raise ValueError("confirmations non reconnues ou répétées")
    if ({"quiet_volatility", "active_volatility"} <= set(confirmations)
            or {"rsi_oversold", "rsi_strength"} <= set(confirmations)):
        raise ValueError("confirmations contradictoires")
    if confirmations and family in {"cash", "hold"}:
        raise ValueError("un benchmark ne prend pas de confirmations")
    if family == "dual_confirmation" and len(confirmations) != 2:
        raise ValueError("deux confirmations sont requises")
    if confirmations:
        result["confirmations"] = sorted(confirmations)
    if family == "ensemble":
        parts = spec.get("components")
        if type(parts) not in (tuple, list) or len(parts) != 2:
            raise ValueError("exactement deux composants sont requis")
        components = [validate_spec(part, _component=True) for part in parts]
        if (any(part["assets"] != result["assets"] for part in components)
                or components[0]["family"] == components[1]["family"]):
            raise ValueError("composants de familles distinctes et actifs identiques requis")
        result["components"] = sorted(components, key=lambda x: x["family"])
    elif "components" in spec:
        raise ValueError("components est réservé aux ensembles")
    return result


class MarketData:
    """Strictly synchronized data; refuse gaps, duplicate dates and bad prices.

    as_of is a cutoff, not an assertion that that day's bar is closed. Source
    collection is responsible for filtering incomplete bars before calling us.
    """

    def __init__(self, bars: Mapping[str, Sequence], as_of: str | None = None):
        cutoff = _day(as_of) if as_of is not None else None
        if not isinstance(bars, Mapping) or not bars or set(bars) - ASSETS:
            raise ValueError("ensemble d'actifs non reconnu ou vide")
        self.opens: dict[str, tuple[float, ...]] = {}
        self.closes: dict[str, tuple[float, ...]] = {}
        dates = None
        for asset, rows in bars.items():
            ds: list[str] = []
            op: list[float] = []
            cl: list[float] = []
            previous = None
            if type(rows) not in (list, tuple):
                raise ValueError(f"barres invalides pour {asset}")
            for row in rows:
                if type(row) not in (list, tuple) or len(row) != 3:
                    raise ValueError(f"barre incomplète pour {asset}")
                day = _day(row[0])
                # Validate chronology in supplied input (including beyond cutoff)
                # so unsorted future data cannot silently alter past alignment.
                if previous is not None and (day - previous).days != 1:
                    raise ValueError(f"jours manquants ou doublons pour {asset}")
                previous = day
                if cutoff is not None and day > cutoff:
                    continue
                ds.append(row[0])
                op.append(_number(row[1], 1e-12, 1e12, "prix à l'ouverture"))
                cl.append(_number(row[2], 1e-12, 1e12, "prix à la clôture"))
            if not ds or (dates is not None and ds != dates):
                raise ValueError("barres vides ou calendriers non synchronisés")
            dates = ds
            self.opens[asset] = tuple(op)
            self.closes[asset] = tuple(cl)
        self.dates = tuple(dates)
        self.index = {day: i for i, day in enumerate(self.dates)}
        self.assets = tuple(sorted(self.opens))
        self._regimes: dict[tuple[str, ...], tuple[str, ...]] = {}

    def bounds(self, start: str | None, end: str | None) -> tuple[int, int]:
        def index(value, default):
            if value is None:
                return default
            _day(value)
            if value not in self.index:
                raise ValueError(f"date absente des données : {value}")
            return self.index[value]

        left, right = index(start, 0), index(end, len(self.dates) - 1) + 1
        if right <= left:
            raise ValueError("fenêtre de simulation vide ou inversée")
        return left, right

    def regimes(self, assets: tuple[str, ...]) -> tuple[str, ...]:
        """Daily classification using only preceding close-to-close returns."""
        if assets not in self._regimes:
            # Equal-weight daily market proxy across the experiment's universe.
            normalized = [
                mean(self.closes[a][i] / self.closes[a][i - 1] - 1 for a in assets)
                for i in range(1, len(self.dates))
            ]
            labels = []
            for i in range(len(self.dates)):
                if i < 21:
                    labels.append("warmup")
                    continue
                observations = normalized[i - 21 : i - 1]
                volatility = pstdev(observations) * sqrt(365)
                trend = 1.0
                for r in observations:
                    trend *= 1 + r
                trend -= 1
                labels.append(
                    "high_volatility" if volatility >= 0.80 else
                    "bullish" if trend >= 0.045 else
                    "bearish" if trend <= -0.045 else "range"
                )
            self._regimes[assets] = tuple(labels)
        return self._regimes[assets]


def _market(bars: MarketData | Mapping) -> MarketData:
    return bars if isinstance(bars, MarketData) else MarketData(bars)


def _rsi(values: tuple[float, ...]) -> float:
    moves = [b - a for a, b in zip(values, values[1:])]
    ups = sum(max(0, d) for d in moves)
    downs = sum(max(0, -d) for d in moves)
    return ups / (ups + downs) if ups + downs else 0.5


def _ema(values: tuple[float, ...], span: int) -> float:
    value, alpha = values[0], 2 / (span + 1)
    for x in values[1:]:
        value += alpha * (x - value)
    return value


def _confirmation(name: str, closes: tuple[float, ...], i: int) -> bool:
    if i < 21:
        return False
    values = closes[i - 21 : i]
    if name == "positive_momentum":
        return values[-1] / values[0] - 1 > 0
    if name == "ema_uptrend":
        return _ema(values, 9) > _ema(values, 21)
    if name in {"rsi_oversold", "rsi_strength"}:
        rsi = _rsi(values[-15:])
        return rsi <= 0.35 if name == "rsi_oversold" else rsi >= 0.55
    volatility = pstdev([b / a - 1 for a, b in zip(values, values[1:])]) * sqrt(365)
    return volatility < 0.50 if name == "quiet_volatility" else volatility >= 0.50


def _signal(spec: dict, closes: tuple[float, ...], i: int, held: bool) -> float | None:
    """Only slices ending at i-1. Missing warmup results in no signal."""
    n, t, f = spec["lookback"], spec["threshold"], spec["family"]
    if i < n + 1:
        return None
    if (not held or f == "dual_confirmation") and not all(
        _confirmation(name, closes, i) for name in spec.get("confirmations", ())
    ):
        return None
    price, past = closes[i - 1], closes[i - n - 1 : i - 1]
    momentum = price / past[0] - 1
    if f == "dual_confirmation":
        return momentum if momentum > (0 if held else t) else None
    if f == "ema_trend":
        values = past + (price,)
        excess = _ema(values, max(2, n // 2)) / _ema(values, n) - 1
        return excess if excess > (0 if held else t) else None
    if f == "ensemble":
        signals = [_signal(part, closes, i, held) for part in spec["components"]]
        return mean(signals) if all(s is not None for s in signals) else None
    if f in {"momentum", "rotation"}:
        return momentum if momentum > (0 if held else t) else None
    if f == "trend":
        excess = price / mean(past) - 1
        return excess if excess > (0 if held else t) else None
    if f == "breakout":
        trigger = mean(past) if held else max(past) * (1 + t)
        return price / trigger - 1 if price > trigger else None
    if f == "mean_reversion":
        # Enter a pullback only above the slow trend; exit when it mean-reverts.
        slow_window = min(180, 3 * n)
        if i < slow_window + 1:
            return None
        slow = mean(closes[i - slow_window - 1 : i - 1])
        discount = 1 - price / mean(past)
        return discount if price > slow and discount > (0 if held else t) else None
    if f == "rsi_reversal":
        rsi = _rsi(past + (price,))
        target = 0.55 if held else max(0.20, 0.38 - t)
        return target - rsi if rsi < target else None
    if f == "volatility_gate":
        returns = [b / a - 1 for a, b in zip(past, past[1:] + (price,))]
        volatility = pstdev(returns) * sqrt(365)
        return momentum if volatility < 0.60 and momentum > (0 if held else t) else None
    raise ValueError("famille sans règle de signal")


@dataclass
class Position:
    units: float
    entry_cost: float
    entered: int


def evaluate(spec: Mapping, bars: MarketData | Mapping, start: str | None = None,
             end: str | None = None, fee: float = DEFAULT_FEE,
             initial: float = DEFAULT_INITIAL, keep_curve: bool = True, *,
             lot_model=None) -> dict:
    """Replay one immutable policy; all USD values are fictitious.

    Fees are a per-side fraction of notional. End-of-day equity includes an
    indicative exit fee on open lots, without claiming an actual closing fill.
    Entry allocations adapt to prior-close regime; existing lots aren't churned
    to rebalance sizing. Drawdown kill switch liquidates at the next available
    daily open and may overshoot the limit on a gap. No borrowing or shorting.
    An optional local lot model may constrain fills for isolated paper studies;
    it is never supplied by a strategy, the roster or a validation gate.
    """
    s, data = validate_spec(spec), _market(bars)
    fee = _number(fee, 0, 0.15, "fee")
    initial = _number(initial, 0.01, 1e9, "initial")
    start_i, end_i = data.bounds(start, end)
    assets = tuple(s["assets"])
    if not set(assets) <= set(data.assets):
        raise ValueError("données absentes pour un actif de la stratégie")
    labels = data.regimes(assets)
    is_baseline = s["family"] in {"cash", "hold"}
    cash = peak = last_equity = initial
    positions: dict[str, Position] = {}
    fees_paid = volume = max_drawdown = 0.0
    stopped = False
    orders = 0
    daily_returns, closed, curve = [], [], []
    regimes = {
        k: {"days": 0, "pnl_usd": 0.0, "fees_paid": 0.0, "orders": 0,
            "exposed_days": 0, "closed_trades": 0, "losing_trades": 0,
            "entry_risk_multiplier": multiplier if not is_baseline else None}
        for k, multiplier in RISK_MULTIPLIER.items()
    }

    def marked(i: int, source: Mapping) -> float:
        return cash + sum(p.units * source[a][i] * (1 - fee) for a, p in positions.items())

    for i in range(start_i, end_i):
        regime = labels[i]
        stats = regimes[regime]
        stats["days"] += 1
        equity_open = marked(i, data.opens)
        peak = max(peak, equity_open)
        max_drawdown = max(max_drawdown, 1 - equity_open / peak)
        if not is_baseline and max_drawdown >= DRAWDOWN_LIMIT:
            stopped = True
        expired = {
            a for a, p in positions.items() if not is_baseline
            and i - p.entered >= s["max_hold_days"]
        }
        if stopped:
            desired: set[str] = set()
        elif s["family"] == "cash":
            desired = set()
        elif s["family"] == "hold":
            desired = set(assets)
        elif (i - start_i) % s["rebalance_days"] == 0:
            signals = [
                (score, a) for a in assets if a not in expired
                if (score := _signal(s, data.closes[a], i, a in positions)) is not None
            ]
            # Deterministic tie break independent of input order. Rotation is
            # intentionally more selective than the other multi-asset families.
            max_positions = 1 if s["family"] == "rotation" else min(2, len(assets))
            desired = {a for _, a in sorted(signals, key=lambda x: (-x[0], x[1]))[:max_positions]}
        else:
            desired = set(positions) - expired

        old_fees, old_orders = fees_paid, orders
        for a in sorted(set(positions) - desired):
            p = positions[a]
            if lot_model is None:
                gross = p.units * data.opens[a][i]
                charge = gross * fee
            else:
                sale = lot_model.sell(a, p.units, data.opens[a][i], fee)
                if sale is None:
                    continue
                gross, charge = sale
            del positions[a]
            cash += gross - charge
            fees_paid += charge
            volume += gross
            orders += 1
            pnl = gross - charge - p.entry_cost
            closed.append(pnl)
            stats["closed_trades"] += 1
            stats["losing_trades"] += pnl < -EPSILON
        for a in sorted(desired - positions.keys()):
            if s["family"] == "hold":
                budget = min(cash, initial / len(assets))
            else:
                allocation = min(s["max_allocation"], 1 / len(assets))
                budget = min(cash, equity_open * allocation * RISK_MULTIPLIER[regime])
            if lot_model is None:
                # Suppress dust (not an exchange minimum-order simulation).
                if budget < initial * 0.001:
                    continue
                gross = budget / (1 + fee)
                units = gross / data.opens[a][i]
            else:
                # No replacement while a sale is blocked; Hold enters only once.
                if set(positions) - desired or (s["family"] == "hold" and i != start_i):
                    continue
                purchase = lot_model.buy(a, budget, data.opens[a][i], fee)
                if purchase is None:
                    continue
                units, gross, budget = purchase
            cash -= budget
            fees_paid += budget - gross
            volume += gross
            orders += 1
            positions[a] = Position(units, budget, i)

        if lot_model is not None:
            lot_model.mark(positions, data.closes, i)
        equity = marked(i, data.closes)
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, 1 - equity / peak)
        if not is_baseline and max_drawdown >= DRAWDOWN_LIMIT:
            stopped = True
        daily_returns.append(equity / last_equity - 1 if last_equity > 0 else 0)
        stats["pnl_usd"] += equity - last_equity
        stats["fees_paid"] += fees_paid - old_fees
        stats["orders"] += orders - old_orders
        stats["exposed_days"] += bool(positions)
        last_equity = equity
        if keep_curve:
            curve.append([data.dates[i], round(equity, 8)])

    gains = sum(x for x in closed if x > EPSILON)
    losses = -sum(x for x in closed if x < -EPSILON)
    sd = stdev(daily_returns) if len(daily_returns) > 1 else 0.0
    net_pct = 100 * (last_equity / initial - 1)
    for metrics in regimes.values():
        for key in ("pnl_usd", "fees_paid"):
            metrics[key] = round(metrics[key], 8)
    return {
        "paper_only": True, "real_orders": False, "fee": fee,
        "start": data.dates[start_i], "end": data.dates[end_i - 1],
        "days": end_i - start_i, "initial_equity": initial, "end_equity": round(last_equity, 8),
        "net_pct": round(net_pct, 8), "cash": round(cash, 8),
        "max_drawdown_pct": round(100 * max_drawdown, 8),
        "closed_trades": len(closed), "winning_trades": sum(x > EPSILON for x in closed),
        "losing_trades": sum(x < -EPSILON for x in closed),
        "filled_orders": orders, "fees_paid": round(fees_paid, 8),
        "turnover_pct": round(100 * volume / initial, 8),
        "exposure_pct": round(
            100 * sum(r["exposed_days"] for r in regimes.values()) / (end_i - start_i), 8
        ),
        "profit_factor": round(gains / losses, 8) if losses > EPSILON else None,
        "sharpe": round(mean(daily_returns) / sd * sqrt(365), 8) if sd > EPSILON else None,
        "stopped": stopped, "regimes": regimes, "curve": curve,
    }


def compare(spec: Mapping, bars: MarketData | Mapping, start: str | None = None,
            end: str | None = None, fee: float = DEFAULT_FEE,
            initial: float = DEFAULT_INITIAL, keep_curve: bool = True) -> dict:
    """Matched clocks and capital. Hold splits equally across the same assets."""
    data, s = _market(bars), validate_spec(spec)
    fee = _number(fee, 0, 0.075, "fee")
    options = dict(start=start, end=end, initial=initial, keep_curve=keep_curve)
    strategy = evaluate(s, data, fee=fee, **options)
    stress = evaluate(s, data, fee=2 * fee, **options)
    hold = evaluate({"family": "hold", "assets": s["assets"]}, data, fee=fee, **options)
    cash = evaluate({"family": "cash", "assets": s["assets"]}, data, fee=fee, **options)
    delta_hold = round(strategy["net_pct"] - hold["net_pct"], 8)
    delta_cash = round(strategy["net_pct"] - cash["net_pct"], 8)
    # These are descriptive decompositions, not inferred causal mechanisms.
    observations = []
    if not strategy["filled_orders"]:
        observations.append("no_fills")
    elif not strategy["closed_trades"]:
        observations.append("no_completed_round_trip")
    if strategy["stopped"]:
        observations.append("drawdown_risk_stop")
    if strategy["net_pct"] > 0 >= stress["net_pct"]:
        observations.append("profit_not_robust_at_double_cost")
    if delta_hold > 0 >= delta_cash:
        observations.append("beats_hold_but_not_cash")
    if strategy["net_pct"] < 0:
        observations.append("net_loss_after_costs")
    if delta_hold > 0 and delta_cash > 0:
        observations.append("beats_hold_and_cash")
    if strategy["net_pct"] > 0 and stress["net_pct"] > 0:
        observations.append("net_gain_at_normal_and_double_cost")
    most_negative = sorted(strategy["regimes"], key=lambda k: strategy["regimes"][k]["pnl_usd"])
    most_positive = sorted(strategy["regimes"], key=lambda k: -strategy["regimes"][k]["pnl_usd"])
    return {
        "strategy": strategy, "stress": stress, "hold": hold, "cash": cash,
        "excess_vs_hold_pct_points": delta_hold, "excess_vs_cash_pct_points": delta_cash,
        "diagnostics": {
            "observations": observations,
            "stress_delta_pct_points": round(stress["net_pct"] - strategy["net_pct"], 8),
            "worst_regime": next((k for k in most_negative if strategy["regimes"][k]["pnl_usd"] < 0), None),
            "best_regime": next((k for k in most_positive if strategy["regimes"][k]["pnl_usd"] > 0), None),
            "attribution_is_descriptive": True,
        },
    }


def _risk_ok(result: dict) -> bool:
    return all(
        not result[k]["stopped"] and result[k]["max_drawdown_pct"] < DRAWDOWN_LIMIT * 100
        for k in ("strategy", "stress")
    )


def validate_history(spec: Mapping, bars: MarketData | Mapping, end: str | None = None,
                     fee: float = DEFAULT_FEE, initial: float = DEFAULT_INITIAL) -> dict:
    """Four expanding-information, disjoint chronological evaluation folds
    and a final blocked 90-day diagnostic. No observations after end are used.

    The same policy is evaluated unchanged in all blocks; no fold-specific fit.
    Even a pass is exploratory historical evidence, not a promotion decision.
    """
    data = _market(bars)
    validate_spec(spec)
    _, end_i = data.bounds(None, end)
    first = MAX_LOOKBACK + 1
    holdout_start = end_i - 90
    if holdout_start - first < 4 * 30:
        return {
            "status": "insufficient_history", "passed": False, "checks": {"sample": False},
            "folds": [], "holdout": None, "historical_only": True,
        }
    boundaries = [first + (holdout_start - first) * n // 4 for n in range(5)]
    def test(a, b):
        return compare(spec, data, start=data.dates[a], end=data.dates[b - 1],
                       fee=fee, initial=initial, keep_curve=False)

    folds = [test(a, b) for a, b in zip(boundaries, boundaries[1:])]
    holdout = test(holdout_start, end_i)
    checks = {
        "sample": True,
        "positive_at_double_cost_each_fold": all(r["stress"]["net_pct"] > 0 for r in folds),
        "beats_hold_most_folds": sum(r["excess_vs_hold_pct_points"] > 0 for r in folds) >= 3,
        "diverse_exits": sum(r["strategy"]["closed_trades"] for r in folds) >= 5,
        "fold_risk": all(_risk_ok(r) for r in folds),
        "holdout_beats_cash_and_hold": min(holdout["excess_vs_hold_pct_points"],
                                         holdout["excess_vs_cash_pct_points"]) > 0,
        "holdout_positive_at_double_cost": holdout["stress"]["net_pct"] > 0,
        "holdout_sufficient_trades": holdout["strategy"]["closed_trades"] >= 3,
        "holdout_risk": _risk_ok(holdout),
    }
    passed = all(checks.values())
    return {
        "status": "historical_gate_passed" if passed else "historical_gate_failed",
        "passed": passed, "checks": checks, "folds": folds, "holdout": holdout,
        "historical_only": True,
    }


def _daily(equity: dict) -> list[float]:
    values = [equity["initial_equity"]] + [row[1] for row in equity["curve"]]
    return [b / a - 1 if a > 0 else 0.0 for a, b in zip(values, values[1:])]


def _lower_bound(returns: list[float], attempts: int) -> float | None:
    """Estimate lower mean with a moving-block bootstrap, multiple-test correction.

    Exploratory approximation, not an independence guarantee or return forecast.
    Fail closed if there are too many attempts for quantile resolution.
    """
    size = len(returns)
    repetitions, block = 4000, 10
    q = 0.05 / (2 * attempts)
    if size < MIN_FORWARD_DAYS or q * repetitions < 1:
        return None
    rng = Random(934015)
    doubled = returns * 2  # circular blocks, without constructing each resample
    block_sums = [sum(doubled[i : i + block]) for i in range(size)]
    count, remainder = divmod(size, block)
    tails = [sum(doubled[i : i + remainder]) for i in range(size)]
    samples = sorted(
        (sum(block_sums[rng.randrange(size)] for _ in range(count))
         + (tails[rng.randrange(size)] if remainder else 0)) / size
        for _ in range(repetitions)
    )
    return samples[int(q * repetitions) - 1]


def validate_forward(spec: Mapping, bars: MarketData | Mapping, start: str,
                     end: str | None = None, attempts: int = 1,
                     fee: float = DEFAULT_FEE, initial: float = DEFAULT_INITIAL) -> dict:
    """Assess one frozen prospective window; callers must preserve its provenance.

    No qualification before 120 closed daily observations, or on revised data.
    Historical screens never use this function to claim prospective evidence.
    """
    attempts = _integer(attempts, 1, 1_000_000, "attempts")
    result = compare(spec, bars, start=start, end=end, fee=fee, initial=initial)
    m = result["strategy"]
    checks = {
        "minimum_days": m["days"] >= MIN_FORWARD_DAYS,
        "minimum_closed_trades": m["closed_trades"] >= MIN_FORWARD_TRADES,
        "minimum_net_gain": m["net_pct"] >= MIN_FORWARD_NET_PCT,
        "beats_hold_and_cash": min(result["excess_vs_hold_pct_points"],
                                  result["excess_vs_cash_pct_points"]) > 0,
        "positive_at_double_cost": result["stress"]["net_pct"] > 0,
        "risk": _risk_ok(result),
        "sharpe_above_one": m["sharpe"] is not None and m["sharpe"] > 1,
        # No losses with >= min trades is eligible *here*; the next independent
        # statistical checks must still pass. Ratio remains null in JSON.
        "profit_factor_above_1_5": (
            m["profit_factor"] is not None and m["profit_factor"] > 1.5
            or m["losing_trades"] == 0 and m["winning_trades"] >= MIN_FORWARD_TRADES
        ),
    }
    bounds = {"excess_vs_hold": None, "excess_vs_cash": None}
    if all(checks.values()):
        s, h = _daily(m), _daily(result["hold"])
        bounds = {
            "excess_vs_hold": _lower_bound([a - b for a, b in zip(s, h)], attempts),
            "excess_vs_cash": _lower_bound(s, attempts),
        }
    checks["confidence"] = all(v is not None and v > 0 for v in bounds.values())
    ok = all(checks.values())
    return {
        "qualified": ok,
        "status": "qualified_paper" if ok else (
            "observing" if not checks["minimum_days"] else "not_qualified"
        ),
        "checks": checks, "results": result, "confidence_lower_bounds": bounds,
        "paper_only": True,
    }


def redundancy(left: dict, right: dict) -> dict:
    """Detect near-identical common-day patterns; avoid correlating empty cash runs."""
    def changes(m):
        return {row[0]: change for row, change in zip(m["curve"], _daily(m))}
    a, b = changes(left), changes(right)
    common = sorted(set(a) & set(b))
    count = len(common)
    exact = count >= 30 and all(abs(a[d] - b[d]) <= 1e-9 for d in common)
    if count < 30:
        corr = None
    else:
        x, y = [a[d] for d in common], [b[d] for d in common]
        mx, my = mean(x), mean(y)
        vx, vy = sum((v - mx) ** 2 for v in x), sum((v - my) ** 2 for v in y)
        corr = (
            max(-1.0, min(1.0, sum((u - mx) * (v - my) for u, v in zip(x, y)) / sqrt(vx * vy)))
            if min(vx, vy) > 1e-15 else None
        )
    return {
        "overlap_days": count, "correlation": round(corr, 8) if corr is not None else None,
        "identical_path": exact, "redundant": exact or (corr is not None and corr >= 0.98),
    }
