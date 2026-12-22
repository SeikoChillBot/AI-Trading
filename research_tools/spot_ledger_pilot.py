"""Research-only immutable ledger, one pair, no network or activation.

In-memory prototype: not a durable store, execution, or proof of a fill.
All state, including derived equity, remains private. The trusted caller must
capture actual receipt times and a frozen signal policy before observation.
Missing observations halt the series rather than backfilling it.
"""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal as D, ROUND_DOWN, ROUND_CEILING
import hashlib

from research_tools.spot_quote_pilot import (
    PAIRS, QUOTE, TAKER, SLIPPAGE, Unavailable, inspect_quote,
    estimate_buy, estimate_sell, utc,
)

STEP = timedelta(minutes=30)
BUDGETS = (D(20), D(50), D(100))


@dataclass(frozen=True)
class Policy:
    pair: str
    first_close: datetime
    registered_at: datetime
    signal_id: str  # immutable externally defined policy digest
    allocation: D = D("0.30")
    shock: D = D(".30")
    drawdown: D = D(".10")

    def __post_init__(self):
        if (self.pair not in PAIRS or utc(self.first_close).timestamp() % 1800
                or utc(self.registered_at) >= self.first_close - STEP
                or not isinstance(self.signal_id, str)
                or len(self.signal_id) != 64
                or any(c not in "0123456789abcdef" for c in self.signal_id)
                or self.allocation != D(".30") or self.shock != D(".30")
                or self.drawdown != D(".10")):
            raise Unavailable("invalid_frozen_policy")

    @property
    def identity(self):
        return hashlib.sha256("|".join(map(str, (
            "research-v1", self.pair, self.first_close.isoformat(),
            self.registered_at.isoformat(), self.signal_id,
            self.allocation, self.shock, self.drawdown,
        ))).encode()).hexdigest()


@dataclass(frozen=True)
class Account:
    start: D
    stress: int
    kind: str
    cash: D
    units: D = D(0)
    fees: D = D(0)
    peak: D = D(0)
    equity: D = D(0)
    worst_dd: D = D(0)
    locked: bool = False
    orders: int = 0
    closures: int = 0
    status: str = "not_observed"
    comparable: bool = True


@dataclass(frozen=True)
class Ledger:
    policy: Policy
    accounts: tuple[Account, ...]
    last_close: datetime | None = None
    observations: int = 0
    halted: bool = False
    halt_reason: str | None = None
    paper_only: bool = True
    real_orders: bool = False


def start(policy):
    if not isinstance(policy, Policy):
        raise Unavailable("policy_required")
    return Ledger(policy, tuple(
        Account(b, stress, kind, b, peak=b, equity=b)
        for b in BUDGETS for stress in (1, 2)
        for kind in ("strategy", "hold", "cash")
    ))


def _value(units, cash, bid, tick, stress):
    """Indicative net mark, not a liquidation guarantee or actual fill."""
    price = (bid*(1-SLIPPAGE*stress)/tick).to_integral_value(rounding=ROUND_DOWN)*tick
    gross = (units*price/QUOTE).to_integral_value(rounding=ROUND_DOWN)*QUOTE
    fee = (gross*TAKER*stress/QUOTE).to_integral_value(rounding=ROUND_CEILING)*QUOTE
    return cash + max(D(0), gross-fee)


def _observe_account(a, p, snapshot, when, signal):
    if a.kind == "cash":
        return replace(a, status="cash")
    if not a.comparable:
        return a
    equity = _value(a.units, a.cash, snapshot.bid, snapshot.tick, a.stress)
    peak = max(a.peak, equity)
    dd = (peak-equity)/peak
    locked = a.locked or (a.kind == "strategy" and dd >= p.drawdown)
    result = replace(a, locked=locked, status="no_action")
    sell = a.kind == "strategy" and a.units > 0 and (locked or signal == "exit")
    buy = a.units == 0 and (
        (a.kind == "strategy" and not locked and signal == "enter")
        or (a.kind == "hold" and a.status == "not_observed")
    )
    if buy or sell:
        try:
            if sell:
                e = estimate_sell(snapshot, held_quantity=a.units, when=when, stress=a.stress)
            else:
                cap = a.cash if a.kind == "hold" else min(a.cash, equity*p.allocation)
                # Round down the cap to supported quote precision; never enlarge.
                cap = (cap/QUOTE).to_integral_value(rounding=ROUND_DOWN)*QUOTE
                e = estimate_buy(snapshot, cash=a.cash, max_budget=cap, when=when, stress=a.stress)
                if a.kind == "strategy":
                    stressed = _value(e.quantity, a.cash+e.cash_change,
                                      snapshot.bid*(1-p.shock), snapshot.tick, a.stress)
                    if stressed < peak*(1-p.drawdown):
                        raise Unavailable("shock_floor_refusal")
            result = replace(result, cash=a.cash+e.cash_change,
                             units=D(0) if sell else e.quantity,
                             fees=a.fees+e.fee, orders=a.orders+1,
                             closures=a.closures+int(sell), status="estimated_"+e.side)
        except Unavailable as exc:
            result = replace(result, status="blocked:"+str(exc),
                             comparable=a.kind != "hold")
    value = _value(result.units, result.cash, snapshot.bid, snapshot.tick, a.stress)
    peak = max(peak, value)
    worst = max(a.worst_dd, dd, (peak-value)/peak)
    return replace(result, peak=peak, equity=value, worst_dd=worst,
                   locked=result.locked or (a.kind == "strategy" and worst >= p.drawdown))


def advance(ledger, *, signal_id, signal, pair_response, status_response,
            book_response, timing):
    """One new consecutive close; identical/older closes are not applied.

    An invalid observation or gap stops this experimental series permanently.
    No alternative price, synthetic backfill, or retrospective fill is allowed.
    Signal is an external frozen policy's result; this module does not validate
    the signal algorithm or prove the caller's clock. No live collector exists.
    """
    if ledger.halted:
        return ledger
    closed = utc(timing.closed_at)
    if ledger.last_close is not None and closed <= ledger.last_close:
        return ledger  # append-only; never overwrite or reapply an observation
    expected = ledger.policy.first_close if ledger.last_close is None else ledger.last_close+STEP
    if closed != expected:
        return replace(ledger, halted=True, halt_reason="missing_consecutive_close")
    if signal_id != ledger.policy.signal_id or signal not in ("enter", "exit", "wait"):
        return replace(ledger, halted=True, halt_reason="signal_policy_mismatch")
    try:
        snapshot = inspect_quote(ledger.policy.pair, pair_response, status_response,
                                 book_response, timing)
    except Unavailable as exc:
        return replace(ledger, halted=True, halt_reason=str(exc))
    accounts = tuple(_observe_account(a, ledger.policy, snapshot, timing.as_of, signal)
                     for a in ledger.accounts)
    return replace(ledger, accounts=accounts, last_close=closed,
                   observations=ledger.observations+1)
