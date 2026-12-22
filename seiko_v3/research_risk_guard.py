"""Research-only paper pre-trade stress veto. Not connected to V3 or any broker.

Fixed scenario: all held and proposed spot assets fall 30% from supplied
marks, with the supplied per-side paper fee and native lot/minimum rules.
An approved *preview* is not a forecast, fill, stop order or loss ceiling.
Do not change frozen robots or enable execution from this module.
"""
from dataclasses import dataclass
from decimal import Decimal as D, InvalidOperation, ROUND_DOWN

from .capital import Lots, MIN_UNITS, QUOTE

SHOCK = D(".30")
DRAWDOWN = D(".10")
ZERO = D(0)


def _decimal(value):
    if isinstance(value, bool):
        raise ValueError("boolean is not a monetary quantity")
    try:
        v = D(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("invalid quantity") from exc
    if not v.is_finite() or v < 0:
        raise ValueError("invalid quantity")
    return v


@dataclass(frozen=True)
class Preview:
    reason: str
    budget: D = ZERO
    units: D = ZERO
    paid: D = ZERO
    stress_equity: D | None = None
    floor: D | None = None

    @property
    def allowed(self):
        return self.reason == "allowed"


def _sale(asset, units, price, fee):
    result = Lots().sell(asset, units, price, fee)
    if result is None:
        return None
    gross, cost = map(_decimal, result)
    return gross - cost


def preview_buy(*, cash, peak, holdings, asset, price, max_budget, fee):
    """Preview one candidate; holdings are (asset, units, current mark) tuples.

    Caller must provide post-sale cash and all still-held positions, and
    refresh those values after each approved preview before a second one.
    This never increases a proposed budget or manufactures a minimum order.
    Use separate normal/doubled-cost trajectories; reject blocked liquidation.
    """
    cash, peak, price, max_budget, fee = map(
        _decimal, (cash, peak, price, max_budget, fee))
    if peak <= 0 or price <= 0 or asset not in MIN_UNITS or fee >= D(".15"):
        raise ValueError("invalid preview inputs")
    seen = set()
    stressed = cash
    marked = cash
    for name, units, mark in holdings:
        units, mark = map(_decimal, (units, mark))
        if name not in MIN_UNITS or name in seen or name == asset or units <= 0 or mark <= 0:
            raise ValueError("invalid holdings")
        seen.add(name)
        current_sale = _sale(name, units, mark, fee)
        stress_sale = _sale(name, units, mark * (1-SHOCK), fee)
        if current_sale is None or stress_sale is None:
            return Preview("existing_lot_not_liquidatable")
        marked += current_sale
        stressed += stress_sale

    floor = max(peak, marked) * (1-DRAWDOWN)
    headroom = stressed - floor
    if headroom <= 0:
        return Preview("no_risk_headroom", stress_equity=stressed, floor=floor)

    # Analytical sizing estimate (entry plus stressed exit). The small quote
    # reserve covers rounding; an actual native preview then checks the exact
    # floor, rather than assuming the formula alone is sufficient.
    loss_per_budget = 1 - (1-SHOCK)*(1-fee)/(1+fee)
    cap = min(cash, max_budget, max(ZERO, (headroom - 2*QUOTE)/loss_per_budget))
    budget = cap.quantize(QUOTE, rounding=ROUND_DOWN)
    if budget <= 0:
        return Preview("no_affordable_budget", stress_equity=stressed, floor=floor)

    lot = Lots().buy(asset, budget, price, fee)
    if lot is None:
        return Preview("entry_below_minimum", stress_equity=stressed, floor=floor)
    units, _, paid = map(_decimal, lot)
    if paid > budget or paid > cash or paid > max_budget:
        return Preview("rounding_guard", stress_equity=stressed, floor=floor)
    stress_sale = _sale(asset, units, price*(1-SHOCK), fee)
    if stress_sale is None:
        return Preview("proposed_lot_not_liquidatable", stress_equity=stressed, floor=floor)
    after = stressed - paid + stress_sale
    if after < floor:
        return Preview("stress_floor_failed", stress_equity=stressed, floor=floor)
    return Preview("allowed", budget, units, paid, after, floor)
