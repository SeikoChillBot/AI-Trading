"""Collect closed sessions and append independent equity paper observations."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile

from seiko_equities.data import ASSETS, NY, SOURCE, collect, sessions
from seiko_equities.integrity import record, verify
from seiko_equities.engine import (CAPITAL, COST_FLOOR, COST_RATE, MIN_TICKET, POLICY, STREAK,
    advance, historical, metrics, qualifies, roster, vacant)

ROOT = Path(__file__).resolve().parents[1]
STATE = "state/seiko_equities/roster.json"
PUBLIC = "docs/v3/bourse/status.json"


def _read(path):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def _write(path, value):
    body = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(body)
        temporary = Path(f.name)
    os.replace(temporary, path)


def advance_state(previous, days, quotes, now):
    current = days[-1]
    wall = now.astimezone(NY).date().isoformat()
    specs = roster()
    if previous is not None:
        verify(previous["integrity"], days, quotes)
    guard = record(days, quotes)
    if previous is None:
        return {"schema": 1, "policy": POLICY, "paper_only": True, "real_orders": False,
                "first_frozen_on": wall, "last_session": current, "gaps": [], "integrity": guard, "robots": [
                    {"spec": s, "historical": historical(s, days, quotes[s["asset"]]),
                     "status": "observing", "streak": 0, "books": vacant(), "history": []}
                    for s in specs]}
    if (previous["paper_only"] is not True or previous["real_orders"] is not False
            or previous["policy"] != POLICY or [r["spec"] for r in previous["robots"]] != specs):
        raise ValueError("Frozen cohort cannot be rewritten")
    prior = previous["last_session"]
    if current < prior or prior not in days:
        raise ValueError("Missing or regressed previously observed market session")
    if current == prior:
        return previous
    pending = [d for d in days if prior < d <= current and d > previous["first_frozen_on"]]
    if not pending:
        return {**previous, "last_session": current, "integrity": guard}
    # A missed scheduled session is not retrospectively traded. Freeze
    # prospective validation and stop simulating new fills for this cohort.
    missed = pending[:-1]
    gaps = previous["gaps"] + missed
    i = len(days) - 1
    robots = []
    for r in previous["robots"]:
        spec = r["spec"]
        if gaps:
            robots.append({**r, "status": "coverage_paused", "streak": 0})
            continue
        points = [quotes[spec["asset"]][d] for d in days]
        closes = [point[1] for point in points[:i]]
        books = advance(r["books"], spec, points, i, closes)
        result = metrics(books)
        history = [*r["history"], {"session": current, **result}]
        streak = r["streak"] + 1 if r["historical"]["passed"] and qualifies(result, history, gaps) else 0
        status = "paper_validated" if streak >= STREAK else "provisional" if streak else "observing"
        robots.append({**r, "books": books, "history": history, "streak": streak, "status": status})
    return {**previous, "last_session": current, "gaps": gaps, "robots": robots, "integrity": guard}


def report(state, now, status="published"):
    state = state or {"robots": [], "last_session": None, "gaps": [], "first_frozen_on": None}
    return {"schema": 1, "paper_only": True, "real_orders": False, "capital_real": 0,
            "currency": "USD", "built_at": now.isoformat(), "status": status,
            "robots": [{k: v for k, v in r.items() if k != "books"} for r in state["robots"]],
            "last_session": state["last_session"], "first_frozen_on": state["first_frozen_on"],
            "gaps": state["gaps"], "capital_per_robot_usd": CAPITAL, "source": SOURCE,
            "calendar": "XNYS – séances régulières US", "assumptions": {
                "fractional_notional_only": True, "per_order_min_usd": COST_FLOOR,
                "per_order_rate_pct": COST_RATE * 100, "minimum_ticket_usd": MIN_TICKET,
                "modeled_prices_not_broker_quotes": True}}


def execute(root=ROOT, now=None, *, get=collect, get_sessions=sessions):
    now = now or datetime.now(timezone.utc)
    state_path, public_path = root / STATE, root / PUBLIC
    previous = _read(state_path)
    try:
        # Keep a complete, published same-day state without refetching on retries.
        current = get_sessions(now)[-1]
        published = _read(public_path) or {}
        if previous and current == previous["last_session"] and published.get("status") == "published" and published.get("last_session") == current:
            return True
        days, quotes = get(now)
        if days[-1] != current or set(quotes) != set(ASSETS):
            raise ValueError("Incomplete market collection")
        state = advance_state(previous, days, quotes, now)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        print("Equity feed suspended:", type(exc).__name__)
        _write(public_path, report(previous, now, "data_unavailable"))
        return False
    result = report(state, now)
    json.dumps(result, allow_nan=False)
    _write(state_path, state)
    _write(public_path, result)
    print("Bourse:", current, len(state["robots"]), "robots; gaps:", len(state["gaps"]))
    return True


def main():
    allowed = os.getenv("SEIKO_EQUITIES_PUBLIC_RESULTS") == "1"
    if not allowed or not os.getenv("APCA_API_KEY_ID") or not os.getenv("APCA_API_SECRET_KEY"):
        status = _read(ROOT / PUBLIC) or {}
        if status.get("status") != "source_not_configured":
            _write(ROOT / PUBLIC, report(None, datetime.now(timezone.utc), "source_not_configured"))
        print("Bourse: no authorized public analytics source configured; no feed called")
        return 0
    return 0 if execute() else 1


if __name__ == "__main__":
    raise SystemExit(main())
