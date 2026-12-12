"""One-off training diagnostics, independent of prospective robot slots."""
from bisect import bisect_right
from datetime import date, timedelta

from seiko_v3.engine import ENGINE_POLICY_VERSION, compare, evaluate, redundancy


def assess_pending(state, market, wall):
    ledger = state.setdefault("research_bench", [])
    completed = {row["hypothesis_id"] for row in ledger}
    excluded = completed | set(state["consumed_hypotheses"])
    pending = [row for row in state["research_queue"] if row["id"] not in excluded][:12]
    if not pending or len(market.dates) <= 90:
        return

    # Don't slide into an old reserved holdout as new candles arrive.
    bound = date.fromisoformat(market.dates[-1]) - timedelta(days=90)
    for robot in state["robots"]:
        holdout = robot.get("historical", {}).get("holdout") or {}
        start = (holdout.get("strategy") or {}).get("start")
        if start:
            bound = min(bound, date.fromisoformat(start) - timedelta(days=1))
    right = bisect_right(market.dates, bound.isoformat())
    left = max(181, right - 120)
    if right - left < 30:
        return
    first, last = market.dates[left], market.dates[right - 1]
    run = dict(start=first, end=last)
    refs = [(r["id"], evaluate(r["spec"], market, **run)) for r in state["robots"]
            if r["status"] != "archived" and r["engine_policy_version"] == ENGINE_POLICY_VERSION]
    for idea in pending:
        spec = idea["spec"]
        result = compare(spec, market, **run)
        strategy = result["strategy"]
        matches = []
        if strategy["filled_orders"]:
            for robot_id, curve in refs:
                if curve["filled_orders"]:
                    sim = redundancy(strategy, curve)
                    if sim["redundant"]:
                        matches.append({"robot_id": robot_id, **sim})
        ledger.append({
            "hypothesis_id": idea["id"], "source": idea["source"], "family": spec["family"],
            "assets": list(spec["assets"]), "recorded_at": idea["recorded_at"], "evaluated_on": wall,
            "first_day": first, "last_day": last, "days": strategy["days"],
            "engine_policy_version": ENGINE_POLICY_VERSION,
            "classification": "training_diagnostic_only",
            "net_pct": strategy["net_pct"], "double_fee_net_pct": result["stress"]["net_pct"],
            "hold_net_pct": result["hold"]["net_pct"], "cash_net_pct": result["cash"]["net_pct"],
            "closed_trades": strategy["closed_trades"], "filled_orders": strategy["filled_orders"],
            "drawdown_pct": strategy["max_drawdown_pct"], "redundant_with": matches,
        })
