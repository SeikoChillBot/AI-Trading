"""Pure research-only quote validation and estimates. No I/O, orders or state.

A newly received REST book is not proof of a fill or a fresh exchange snapshot.
Never publish its prices/quantities without applicable rights.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D, ROUND_CEILING, ROUND_DOWN, InvalidOperation

# Verified public Spot pair metadata, FR request 2026-12-22.
PAIRS = {
    "XBTUSD": ("XXBTZUSD", "0.00006", "0.1"),
    "ETHUSD": ("XETHZUSD", "0.002", "0.01"),
    "SOLUSD": ("SOLUSD", "0.05", "0.01"),
}
LOT, QUOTE, COST_MIN = D("0.00000001"), D("0.00001"), D("0.5")
TAKER, SLIPPAGE = D(".008"), D(".0005")


class Unavailable(ValueError):
    """Reject the observation; do not reconstruct a missing fill."""


def dec(value, *, zero=False):
    if not isinstance(value, (str, D)) or len(str(value)) > 48:
        raise Unavailable("invalid_decimal")
    try:
        n = D(value)
    except InvalidOperation:
        raise Unavailable("invalid_decimal") from None
    if not n.is_finite() or not (D(0) if zero else D("1e-18")) <= n <= D("1e12"):
        raise Unavailable("invalid_decimal")
    if n.as_tuple().exponent < -18:
        raise Unavailable("invalid_decimal")
    return n


def utc(t):
    if not isinstance(t, datetime) or t.tzinfo is None or t.utcoffset() != timedelta(0):
        raise Unavailable("utc_required")
    return t


def seconds(a, b):
    return (utc(b) - utc(a)).total_seconds()


@dataclass(frozen=True)
class Timing:
    closed_at: datetime
    signal_received: datetime
    decided: datetime
    requested: datetime
    received: datetime
    as_of: datetime
    clock_requested: datetime
    clock_received: datetime
    server_unix: int
    age_seconds: int | None = None

    def check(self):
        # Strictly after the close, not a quote requested before decision.
        if utc(self.closed_at).timestamp() % 1800 != 0:
            raise Unavailable("unaligned_close")
        if not (0 < seconds(self.closed_at, self.signal_received) <= 1800
                and 0 <= seconds(self.signal_received, self.decided) <= 60
                and 0 <= seconds(self.decided, self.requested) <= 5
                and 0 < seconds(self.requested, self.received) <= 10
                and 0 <= seconds(self.received, self.as_of) <= 5):
            raise Unavailable("invalid_observation_time")
        if not (0 < seconds(self.clock_requested, self.clock_received) <= 10
                and 0 <= seconds(self.clock_received, self.requested) <= 30
                and type(self.server_unix) is int):
            raise Unavailable("invalid_clock_check")
        # A seconds-precision server timestamp is only a clock sanity check.
        if not (self.clock_requested.timestamp()-1 <= self.server_unix
                <= self.clock_received.timestamp()+1):
            raise Unavailable("clock_mismatch")
        if self.age_seconds is not None and (type(self.age_seconds) is not int
                                               or self.age_seconds != 0):
            raise Unavailable("cached_or_invalid_age")


@dataclass(frozen=True)
class Snapshot:
    asset: str
    minimum: D
    tick: D
    ask: D
    ask_size: D
    bid: D
    bid_size: D
    received: datetime


def inspect_quote(asset, pair_response, status_response, book_response, timing):
    """Validate explicit response envelopes. The returned quote stays private."""
    timing.check()
    if not isinstance(asset, str) or asset not in PAIRS:
        raise Unavailable("unknown_pair")

    def result(obj):
        if not isinstance(obj, dict) or obj.get("error") != [] or not isinstance(obj.get("result"), dict):
            raise Unavailable("response_error")
        return obj["result"]

    key, minimum, tick = PAIRS[asset]
    minimum, tick = D(minimum), D(tick)
    if result(status_response).get("status") != "online":
        raise Unavailable("market_unavailable")
    row = result(pair_response).get(key)
    if not isinstance(row, dict) or row.get("altname") != asset or row.get("status") != "online":
        raise Unavailable("pair_unavailable")
    if (dec(row.get("ordermin")) != minimum or dec(row.get("costmin")) != COST_MIN
            or dec(row.get("tick_size")) != tick
            or type(row.get("lot_decimals")) is not int or row["lot_decimals"] != 8
            or type(row.get("cost_decimals")) is not int or row["cost_decimals"] != 5):
        raise Unavailable("metadata_changed")
    result_book = result(book_response)
    if set(result_book) != {key} or not isinstance(result_book[key], dict):
        raise Unavailable("wrong_book")
    book = result_book[key]

    def levels(side, reverse):
        rows = book.get(side)
        if not isinstance(rows, list) or not 1 <= len(rows) <= 5:
            raise Unavailable("invalid_depth")
        items = []
        for v in rows:
            if not isinstance(v, list) or len(v) != 3 or type(v[2]) is not int:
                raise Unavailable("invalid_level")
            price, size = dec(v[0]), dec(v[1])
            if price % tick or size % LOT or not 0 < v[2] <= timing.received.timestamp()+1:
                raise Unavailable("invalid_price_size_or_time")
            items.append((price, size))
        prices = [v[0] for v in items]
        if len(set(prices)) != len(prices) or prices != sorted(prices, reverse=reverse):
            raise Unavailable("invalid_level_order")
        return items[0]

    ask, ask_size = levels("asks", False)
    bid, bid_size = levels("bids", True)
    if bid >= ask:
        raise Unavailable("crossed_book")
    return Snapshot(asset, minimum, tick, ask, ask_size, bid, bid_size, timing.received)


@dataclass(frozen=True)
class Estimate:
    """Mathematical hypothetical only: not a fill, order or return."""
    side: str
    quantity: D
    price_assumption: D
    gross: D
    fee: D
    cash_change: D
    paper_only: bool = True
    real_orders: bool = False


def _round(value, step, mode):
    return (value / step).to_integral_value(rounding=mode) * step


def _parameters(s, when, stress):
    if not isinstance(s, Snapshot) or not 0 <= seconds(s.received, when) <= 5:
        raise Unavailable("stale_quote")
    if s.asset not in PAIRS or s.minimum != D(PAIRS[s.asset][1]) or s.tick != D(PAIRS[s.asset][2]):
        raise Unavailable("invalid_snapshot_metadata")
    for value in (s.ask, s.bid, s.ask_size, s.bid_size):
        dec(value)
    if s.bid >= s.ask or s.ask % s.tick or s.bid % s.tick or s.ask_size % LOT or s.bid_size % LOT:
        raise Unavailable("invalid_snapshot_book")
    if type(stress) is not int or stress not in (1, 2):
        raise Unavailable("invalid_cost_stress")
    return TAKER * stress, SLIPPAGE * stress


def estimate_buy(snapshot, *, cash, max_budget, when, stress=1):
    """Cap debit at cash and max_budget; refuse insufficient visible top size."""
    rate, slip = _parameters(snapshot, when, stress)
    budget = min(dec(cash, zero=True), dec(max_budget, zero=True))
    price = _round(snapshot.ask * (1+slip), snapshot.tick, ROUND_CEILING)

    def amounts(n):
        actual = D(n)*LOT*price
        gross = _round(actual, QUOTE, ROUND_CEILING)
        fee = _round(gross*rate, QUOTE, ROUND_CEILING)
        return actual, gross, fee

    # Binary search exact maximal affordable integer lot count. No increase
    # to meet exchange minima, no assumption of partial or deeper fills.
    lo, hi = 0, int(budget/(price*LOT))+1
    while lo+1 < hi:
        mid = (lo+hi)//2
        _, gross, charge = amounts(mid)
        if gross+charge <= budget:
            lo = mid
        else:
            hi = mid
    units = D(lo)*LOT
    actual, gross, charge = amounts(lo)
    if units < snapshot.minimum or actual < COST_MIN:
        raise Unavailable("below_minimum")
    if units > snapshot.ask_size:
        raise Unavailable("insufficient_visible_size")
    return Estimate("buy", units, price, gross, charge, -(gross+charge))


def estimate_sell(snapshot, *, held_quantity, when, stress=1):
    """Estimate liquidation only of the supplied held quantity, never short."""
    rate, slip = _parameters(snapshot, when, stress)
    units = dec(held_quantity)
    if units % LOT or units < snapshot.minimum:
        raise Unavailable("below_minimum_or_precision")
    if units > snapshot.bid_size:
        raise Unavailable("insufficient_visible_size")
    price = _round(snapshot.bid*(1-slip), snapshot.tick, ROUND_DOWN)
    gross = _round(units*price, QUOTE, ROUND_DOWN)
    if gross < COST_MIN:
        raise Unavailable("below_minimum")
    charge = _round(gross*rate, QUOTE, ROUND_CEILING)
    if gross <= charge:
        raise Unavailable("nonpositive_proceeds")
    return Estimate("sell", units, price, gross, charge, gross-charge)
