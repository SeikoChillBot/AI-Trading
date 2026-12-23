"""Illustrative EUR ETF round-trip cost floor; isolated, no network/market data/orders.

This is an algebraic preflight, not a simulator or broker recommendation. All
fee/spread inputs are scenario parameters; callers must verify instrument,
minimum order, trading venue and actual costs before any future paper strategy.
"""
from decimal import Decimal as D
from dataclasses import dataclass

@dataclass(frozen=True)
class CostFloor:
    status: str
    allocated_eur: D
    entry_notional_eur: D | None = None
    gross_return_fraction: D | None = None


def _decimal(value):
    if isinstance(value, bool):
        raise ValueError('boolean is not a monetary parameter')
    try:
        d = D(str(value))
    except Exception as exc:
        raise ValueError('invalid decimal') from exc
    if not d.is_finite():
        raise ValueError('nonfinite parameter')
    return d


def roundtrip_cost_floor(capital, *, allocation=1, buy_fixed=0, sell_fixed=0,
                         buy_rate=0, sell_rate=0, ask_markup=0,
                         bid_markdown=0, minimum_order=1, stress=1):
    """Required gross *mark-price* increase to restore allocated EUR cash.

    Entire entry cash budget includes its fixed and proportional costs, so the
    principal is less than the budget. Price markup/markdown are relative to
    an illustrative mid, NOT an observed spread. Fractional notional fills
    assumed solely to measure a lower-bound cost; no taxes or slippage.
    """
    c, a, bf, sf, br, sr, ask, bid, mn, m = map(_decimal, (
        capital, allocation, buy_fixed, sell_fixed, buy_rate, sell_rate,
        ask_markup, bid_markdown, minimum_order, stress))
    if c <= 0 or not 0 < a <= 1 or min(bf, sf, br, sr, ask, bid) < 0 or mn <= 0 or m < 1:
        raise ValueError('invalid capital, allocation, fee, minimum or stress')
    bf, sf, br, sr, ask, bid = [x*m for x in (bf, sf, br, sr, ask, bid)]
    if max(br, sr, ask, bid) >= 1:
        raise ValueError('rate or spread outside modeled bounds')
    budget = c*a
    if budget <= bf:
        return CostFloor('blocked_entry_fixed_fee', budget)
    notional = (budget-bf)/(1+br)
    if notional < mn:
        return CostFloor('blocked_entry_minimum', budget, notional)
    if (budget+sf)/(1-sr) < mn:
        return CostFloor('blocked_exit_minimum', budget, notional)
    required = (budget+sf)/(budget-bf)*(1+br)*(1+ask)/((1-sr)*(1-bid))-1
    return CostFloor('illustrative_only', budget, notional, required)
