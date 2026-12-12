"""Frozen V3 cohorts and append-only prospective observations; no order client."""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from seiko_v3.engine import (
    ENGINE_POLICY_VERSION, MarketData, evaluate, redundancy, validate_forward,
    validate_history, validate_spec,
)

from seiko_v3.bench import assess_pending

ROSTER_SIZE, MIN_DAYS, MIN_TRADES, VALIDATION_STREAK = 30, 120, 12, 14
ASSETS = ("BTC", "ETH", "SOL")
MAPPING = {"trend_following": "trend", "ema_trend": "trend", "momentum": "momentum",
           "mean_reversion": "mean_reversion", "breakout": "breakout",
           "rsi_reversal": "rsi_reversal", "volatility_gate": "volatility_gate"}
ARCHIVES = [
    {"label": "Robots historiques · V1 / V2", "kind": "legacy", "href": "../legacy.html",
     "paths": ["reports/history.csv", "reports/realistic_history.csv", "reports/realistic_orders.csv",
               "reports/multi_asset_history.csv", "reports/multi_asset_orders.csv",
               "reports/multi_asset_micro_history.csv", "reports/multi_asset_micro_orders.csv",
               "reports/robot_evolution_events.jsonl", "reports/robot_evolution.json", "state/"]},
    {"label": "Project Alpha · indépendant", "kind": "alpha", "href": "../alpha/",
     "paths": ["project_alpha/data/state.json", "project_alpha/data/bars.json", "docs/alpha/status.json"]},
    {"label": "Recherche et essais historiques", "kind": "research",
     "href": "https://github.com/SeikoChillBot/AI-Trading/tree/main/reports",
     "paths": ["reports/scientific_memory.json", "reports/strategy_forward.json",
               "reports/strategy_foundry.json", "state/strategy_knowledge_base.json"]},
]


def _digest(obj):
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return deepcopy(default)


def _num(value, default=0.0):
    return float(value) if type(value) in (float, int) and math.isfinite(value) else default


def _knowledge(root):
    memory = _read(root / "reports/scientific_memory.json", {})
    catalog = _read(root / "state/strategy_knowledge_base.json", {})
    forward = _read(root / "reports/strategy_forward.json", {})
    trials = {r["id"]: r for r in forward.get("trials", [])
              if isinstance(r, dict) and isinstance(r.get("id"), str)}
    evidence = []
    for row in catalog.get("ideas", []):
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        spec = row.get("spec") or {}
        result = row.get("latest_result") or {}
        asset = str(spec.get("asset", "")).removesuffix("USD")
        family = MAPPING.get(spec.get("logic"))
        if family is None or asset not in ASSETS:
            continue
        try:
            base = validate_spec({"family": family, "assets": [asset], "lookback": spec["lookback_days"],
                                  "threshold": spec["threshold_pct"] / 100,
                                  "max_hold_days": max(7, spec.get("max_hold_days", 7)),
                                  "confirmations": spec.get("confirmations", []),
                                  "rebalance_days": 5, "max_allocation": .35})
        except (ValueError, KeyError, TypeError):
            continue
        net = _num(result.get("average_net_pct"), -100)
        stressed = _num(result.get("average_double_cost_net_pct"), -100)
        excess = _num(result.get("average_excess_vs_hold_points"), -100)
        drawdown = _num(result.get("max_drawdown_pct"), 100)
        trades = _num(result.get("closed_trades"))
        # Beating a losing Hold while remaining in cash is not a good parent.
        score = min(net, stressed, excess) - .25 * drawdown - (5 if trades < 3 else 0)
        # Sparse legacy forward outcomes can provide weak corroboration only.
        # They belong to different policies and never transfer validation.
        observation = trials.get(row["id"], {})
        if _num(observation.get("observed_days")) >= 14 and _num(observation.get("closed_trades")) >= 3:
            forward_score = min(_num(observation.get("net_pct")),
                                _num(observation.get("excess_vs_hold_points")))
            score += .2 * max(-10, min(10, forward_score))
        evidence.append((score, row["id"], base))
    evidence.sort(key=lambda t: (-t[0], t[1]))
    return evidence, {
        "mode": "historical_exploration_only",
        "hypotheses_read": len(catalog.get("ideas", [])),
        "compatible_candidates": len(evidence),
        "historical_trials_recorded": memory.get("recorded_hypotheses", 0),
        "historical_forward_tracked": forward.get("tracked", 0),
        "historical_forward_sufficient": sum(t.get("sufficient_evidence") is True
                                              for t in trials.values()),
        "failure_patterns": memory.get("failure_patterns", {}),
        "source_sha256": {k: _digest(v) for k, v in
                          (("scientific_memory", memory), ("legacy_catalog", catalog), ("legacy_forward", forward))},
    }


def _enqueue_research(state, research, wall):
    """Retain bounded, safe hypotheses while all prospective slots are occupied."""
    seen = {h["id"] for h in state["research_queue"]}
    valid_ids = {r["id"] for r in state["robots"]}
    for raw in (research or {}).get("hypotheses", []):
        if not isinstance(raw, dict):
            continue
        hid = raw.get("id")
        if (not isinstance(hid, str) or not 1 <= len(hid) <= 100
                or not all(c.isascii() and (c.isalnum() or c in "_-") for c in hid)
                or hid in seen):
            continue
        try:
            spec = validate_spec(raw.get("spec"))
        except (TypeError, ValueError):
            continue
        if spec["family"] in {"hold", "cash"}:
            continue
        ancestry = raw.get("parent_ids", [])
        if not isinstance(ancestry, list):
            ancestry = []
        parents = list(dict.fromkeys(pid for pid in ancestry
                                     if isinstance(pid, str) and pid in valid_ids))
        source = raw.get("source")
        if source not in ("gemini_structured", "local_fallback"):
            source = "bounded_research"
        state["research_queue"].append({"id": hid, "spec": spec, "source": source,
                                        "parent_ids": parents, "recorded_at": wall})
        seen.add(hid)


def _proposals(state, evidence, origin):
    vetted = sorted((r for r in state["robots"] if r["status"] == "paper_validated"),
                    key=lambda r: (-_num(r["latest"]["results"]["strategy"]["net_pct"]), r["id"]))
    bases = [(r["id"], None, r["spec"]) for r in vetted if r["spec"]["family"] != "ensemble"]
    bases += [(None, ref, spec) for _, ref, spec in evidence]
    for family in ("trend", "momentum", "breakout", "mean_reversion", "rsi_reversal", "volatility_gate"):
        for asset in ASSETS:
            bases.append((None, None, validate_spec(
                {"family": family, "assets": [asset], "lookback": 30, "max_hold_days": 35,
                 "rebalance_days": 5, "max_allocation": .35})))
    seen = set()
    unique = []
    for pid, ref, spec in bases:
        key = (spec["family"], tuple(spec["assets"]))
        if key not in seen:
            unique.append((pid, ref, spec))
            seen.add(key)
    if origin == "improve":
        for delta in (10, 25, -5, 40):
            for pid, ref, base in unique:
                spec = dict(base, lookback=max(5, min(180, base["lookback"] + delta)),
                            max_hold_days=max(14, base["max_hold_days"]),
                            max_allocation=min(.35, base["max_allocation"]),
                            rebalance_days=min(14, base["rebalance_days"] + 2))
                yield spec, [pid] if pid else [], [ref] if ref else [], None, (
                    "Tester moins de rééquilibrages et une exposition plafonnée : "
                    "les coûts et le drawdown reviennent dans les échecs historiques.")
    elif origin == "combine":
        for i, (lp, lr, a) in enumerate(unique):
            for rp, rr, b in unique[i + 1:]:
                if a["assets"] != b["assets"] or a["family"] == b["family"]:
                    continue
                # Preserve the source ideas, plus a bounded active alternative
                # without stacking restrictive confirmations from both legs.
                for relaxed in (False, True):
                    left, right = a, b
                    if relaxed:
                        if not (a.get("confirmations") or b.get("confirmations")):
                            continue
                        left = {k: v for k, v in a.items() if k != "confirmations"}
                        right = {k: v for k, v in b.items() if k != "confirmations"}
                    spec = {"family": "ensemble", "assets": a["assets"],
                        "lookback": max(a["lookback"], b["lookback"]),
                            "components": sorted((left, right), key=_digest), "rebalance_days": 7,
                            "max_hold_days": 30, "max_allocation": .30}
                    yield spec, [p for p in (lp, rp) if p], [p for p in (lr, rr) if p], None, (
                        "Tester l'accord de deux familles de signaux sur un marché commun.")
    else:
        queued = sorted(state["research_queue"],
                        key=lambda h: h["source"] != "gemini_structured")
        for hypo in queued:
            description = ("Hypothèse structurée Gemini validée comme donnée."
                           if hypo["source"] == "gemini_structured"
                           else "Hypothèse bornée de recherche locale.")
            yield hypo["spec"], hypo["parent_ids"], [], hypo["id"], description
        for lookback in (54, 91, 22, 126):
            for asset in ASSETS:
                for family in ("rsi_reversal", "volatility_gate", "momentum"):
                    yield {"family": family, "assets": [asset], "lookback": lookback,
                           "rebalance_days": 5, "max_hold_days": 30, "max_allocation": .25}, [], [], None, (
                        "Explorer une fenêtre nouvelle, sans pré-sélection de performance.")


def _snapshot(forward, day, status):
    r = forward["results"]
    s = r["strategy"]
    return {"as_of": day, "status": status, "observations": s["days"],
            "net_pct": s["net_pct"], "hold_pct": r["hold"]["net_pct"],
            "cash_pct": r["cash"]["net_pct"], "stress_pct": r["stress"]["net_pct"],
            "equity": s["end_equity"], "drawdown_pct": s["max_drawdown_pct"],
            "closed_trades": s["closed_trades"]}


def _strip_curves(obj):
    if isinstance(obj, dict):
        return {k: _strip_curves(v) for k, v in obj.items() if k != "curve"}
    if isinstance(obj, list):
        return [_strip_curves(v) for v in obj]
    return obj


def _identity(r):
    keys = ("generation", "origin", "spec", "parents", "evidence_refs",
            "launched_after", "hypothesis_id", "engine_policy_version")
    return "v3-" + _digest({k: r[k] for k in keys})[:20]


def _event(state, day, kind, robot, reason):
    state["decisions"].append({"as_of": day, "type": kind, "robot_id": robot, "reason": reason})


def _new_state():
    return {"schema": 1, "mode": "paper_only", "paper_only": True, "real_orders": False,
            "capital_real": 0, "paper_start_usd_per_robot": 1000, "as_of": None,
            "bars_prefix_sha256": None, "validation_attempts": 0, "robots": [], "generations": [],
            "decisions": [], "research_queue": [], "consumed_hypotheses": [], "research_bench": [],
            "archives": deepcopy(ARCHIVES), "knowledge": {}}


def _validate_state(state):
    if (state.get("schema") != 1 or state.get("mode") != "paper_only" or
            state.get("paper_only") is not True or state.get("real_orders") is not False or
            type(state.get("capital_real")) is not int or state["capital_real"] != 0):
        raise ValueError("Invalid or non-paper V3 state")
    seen, specs = set(), set()
    for r in state["robots"]:
        if (r["id"] != _identity(r) or r["id"] in seen or
                not set(r["parents"]).issubset(seen) or validate_spec(r["spec"]) != r["spec"]):
            raise ValueError("Invalid frozen robot definition or ancestry")
        fp = _digest(r["spec"])
        if fp in specs:
            raise ValueError("Duplicate robot rule")
        dates = [d["as_of"] for d in r["history"]]
        gaps = r["missed_observations"]
        if (dates != sorted(set(dates)) or gaps != sorted(set(gaps)) or set(dates) & set(gaps)
                or any(d <= r["launched_after"] or d > state["as_of"] for d in dates + gaps)):
            raise ValueError("Invalid prospective chronology")
        if (type(r["streak"]) is not int or r["streak"] < 0 or
                r["status"] == "paper_validated" and (
                    gaps or r["streak"] < VALIDATION_STREAK or len(dates) < MIN_DAYS or
                    not r["historical"]["passed"] or not _strict_forward(r["latest"]))):
            raise ValueError("Invalid paper validation status")
        if r["status"] not in {"observing", "provisional", "paper_validated", "archived"}:
            raise ValueError("Invalid robot status")
        seen.add(r["id"])
        specs.add(fp)
    if state["validation_attempts"] != len(seen):
        raise ValueError("Mismatched validation multiplicity")
    queued = [h["id"] for h in state["research_queue"]]
    consumed = set(state["consumed_hypotheses"])
    if (len(set(queued)) != len(queued) or len(consumed) != len(state["consumed_hypotheses"])
            or not consumed.issubset(queued)):
        raise ValueError("Invalid research queue lineage")
    bench = state.get("research_bench", [])
    assessed = [r["hypothesis_id"] for r in bench]
    if (len(assessed) != len(set(assessed)) or not set(assessed).issubset(queued)
            or any(r["classification"] != "training_diagnostic_only"
                   or not r["first_day"] <= r["last_day"] < r["evaluated_on"] for r in bench)):
        raise ValueError("Invalid research bench lineage")


def _prefix(bars, day):
    return _digest({a: [[d, float(o), float(c)] for d, o, c in rows if d <= day]
                    for a, rows in bars.items()})


def _strict_forward(forward):
    r = forward["results"]
    s = r["strategy"]
    return (forward["qualified"] and s["days"] >= MIN_DAYS and s["closed_trades"] >= MIN_TRADES
            and s["net_pct"] >= 2.0 and s["net_pct"] > max(r["cash"]["net_pct"], r["hold"]["net_pct"])
            and s["max_drawdown_pct"] <= 10.0 and r["stress"]["net_pct"] > 0)


def _observe(state, md, day, wall):
    expected = (date.fromisoformat(wall) - timedelta(days=1)).isoformat()
    for r in state["robots"]:
        if r["status"] == "archived":
            continue
        if r["engine_policy_version"] != ENGINE_POLICY_VERSION:
            raise ValueError("Frozen cohort policy changed; preserve its evaluator or launch a new cohort")
        dates = [d for d in md.dates if d > r["launched_after"]]
        if not dates:
            continue
        previous = max([r["launched_after"]] + [d["as_of"] for d in r["history"]] + r["missed_observations"])
        unrecorded = [d for d in dates if d > previous]
        missed = [d for d in unrecorded if d != day or day != expected]
        if missed:
            r["missed_observations"].extend(missed)
            r["streak"] = 0
            r["status"] = "observing"
            _event(state, day, "coverage_gap", r["id"],
                   f"{len(missed)} clôture(s) reçue(s) en retard; la cohorte ne peut être validée.")
        if not unrecorded or unrecorded[-1] != expected:
            continue
        fw = validate_forward(r["spec"], md, dates[0], end=day,
                              attempts=max(1, state["validation_attempts"]))
        strict = bool(not r["missed_observations"] and r["historical"]["passed"] and _strict_forward(fw))
        r["streak"] = r["streak"] + 1 if strict else 0
        status = ("paper_validated" if r["streak"] >= VALIDATION_STREAK else
                  "provisional" if strict else "observing")
        snap = _snapshot(fw, day, status)
        snap["modeled_days"] = snap["observations"]
        snap["observations"] = len(r["history"]) + 1
        reason = None
        if not strict and snap["observations"] >= MIN_DAYS and snap["closed_trades"] >= MIN_TRADES:
            status = "archived"
            reason = "Seuils historiques, couverture ou seuils prospectifs non atteints après évaluation."
        elif snap["modeled_days"] >= 2 * MIN_DAYS and (
                snap["closed_trades"] < MIN_TRADES or r["missed_observations"]):
            status = "archived"
            reason = "Activité ou couverture insuffisante après 240 clôtures; résultat indéterminé."
        elif status == "paper_validated":
            reason = "Les 14 clôtures consécutives satisfont les seuils paper-only."
        elif r["status"] == "paper_validated":
            reason = "Retrait de qualification après un échec d’un seuil prospectif."
        if status != r["status"] and reason:
            _event(state, day, status, r["id"], reason)
        r["status"], snap["status"] = status, status
        r["history"].append(snap)
        r["latest"] = _strip_curves(fw)


def _launch(state, md, root, wall):
    slots = ROSTER_SIZE - sum(r["status"] != "archived" for r in state["robots"])
    if slots <= 0:
        return
    evidence, knowledge = _knowledge(root)
    state["knowledge"] = knowledge
    gen = len(state["generations"]) + 1
    sequence = ("improve", "combine", "improve", "explore", "improve",
                "combine", "improve", "explore", "combine", "improve")
    beginning = len(state["robots"])
    excluded = {_digest(r["spec"]) for r in state["robots"]}
    origins = ("improve", "combine", "explore")
    allocation = dict.fromkeys(origins, 0)
    redundant = 0
    # Redundancy must not use the held-out 90-day diagnostic window. It is
    # only a pre-freeze design screen; it contributes no validation evidence.
    cutoff = len(md.dates) - 91
    train_start = max(181, cutoff - 119)
    train_curves = {}
    if cutoff - train_start >= 30:
        for robot in state["robots"]:
            if robot["status"] != "archived":
                train_curves[robot["id"]] = evaluate(
                    robot["spec"], md, start=md.dates[train_start], end=md.dates[cutoff])
    # Freeze all picks before inspecting any holdout result. Score only
    # established activity and diversify exposures, never rank by return here.
    pools = {}
    consumed = set(state["consumed_hypotheses"])
    have_train = cutoff - train_start >= 30
    for origin in origins:
        pool = []
        seen_specs = set()
        for raw, parents, refs, hid, reason in _proposals(state, evidence, origin):
            try:
                spec = validate_spec(raw)
            except (TypeError, ValueError):
                continue
            fp = _digest(spec)
            if (spec["family"] in {"hold", "cash"} or fp in excluded or fp in seen_specs
                    or hid and hid in consumed):
                continue
            seen_specs.add(fp)
            behavior = (evaluate(spec, md, start=md.dates[train_start], end=md.dates[cutoff])
                        if have_train else None)
            pool.append((spec, behavior, parents, refs, hid, reason, fp))
        pools[origin] = pool
    asset_counts = dict.fromkeys(ASSETS, 0)
    family_counts = {}
    for robot in state["robots"]:
        if robot["status"] != "archived":
            for asset in robot["spec"]["assets"]:
                asset_counts[asset] += 1
            family = robot["spec"]["family"]
            family_counts[family] = family_counts.get(family, 0) + 1
    for i in range(slots):
        origin = sequence[(beginning + i) % len(sequence)]
        def priority(item):
            spec, behavior, _, _, hid, _, _ = item
            trades = behavior["closed_trades"] if behavior else 0
            orders = behavior["filled_orders"] if behavior else 0
            return (-min(trades, 2), -bool(orders), min(asset_counts[a] for a in spec["assets"]),
                    family_counts.get(spec["family"], 0), -bool(hid))

        for item in sorted(pools[origin], key=priority):
            spec, behavior, parents, refs, hid, reason, fp = item
            pools[origin].remove(item)
            if fp in excluded or hid and hid in consumed:
                continue
            if behavior and behavior["filled_orders"] and any(
                    curve["filled_orders"] and redundancy(behavior, curve)["redundant"]
                    for curve in train_curves.values()):
                redundant += 1
                continue
            historical = _strip_curves(validate_history(spec, md, end=md.dates[-1]))
            if behavior is not None and spec["family"] == "ensemble":
                components = [evaluate(part, md, start=md.dates[train_start], end=md.dates[cutoff])
                              for part in spec["components"]]
                diagnostic = redundancy(*components)
                historical["component_diagnostic"] = {
                    "evidence_kind": "pre_holdout_diagnostic_only",
                    "last_day": md.dates[cutoff],
                    "component_correlation": diagnostic["correlation"],
                    "days_compared": diagnostic["overlap_days"],
                    "component_trade_counts": [c["closed_trades"] for c in components],
                    "ensemble_net_pct": behavior["net_pct"],
                    "component_net_pct": [c["net_pct"] for c in components],
                    "ensemble_drawdown_pct": behavior["max_drawdown_pct"],
                    "component_drawdown_pct": [c["max_drawdown_pct"] for c in components],
                }
            if behavior is not None:
                historical["selection_train"] = {
                    "first_day": md.dates[train_start], "last_day": md.dates[cutoff],
                    "filled_orders": behavior["filled_orders"], "closed_trades": behavior["closed_trades"],
                    "evidence_kind": "activity_screen_only",
                }
            r = {"generation": gen, "origin": origin, "spec": spec, "parents": parents,
                 "evidence_refs": refs, "hypothesis_id": hid, "launched_after": wall,
                 "engine_policy_version": ENGINE_POLICY_VERSION,
                 "historical": historical, "historical_as_of": md.dates[-1],
                 "status": "observing", "streak": 0, "latest": None, "history": [],
                 "missed_observations": []}
            r["id"] = _identity(r)
            state["robots"].append(r)
            if behavior is not None:
                train_curves[r["id"]] = behavior
            if hid:
                state["consumed_hypotheses"].append(hid)
                consumed.add(hid)
            for asset in spec["assets"]:
                asset_counts[asset] += 1
            family_counts[spec["family"]] = family_counts.get(spec["family"], 0) + 1
            state["validation_attempts"] += 1
            _event(state, wall, "launched", r["id"], reason)
            allocation[origin] += 1
            excluded.add(fp)
            break
    if len(state["robots"]) > beginning:
        state["generations"].append({"id": gen, "launched_after": wall, "allocation": allocation,
                                     "robot_ids": [r["id"] for r in state["robots"][beginning:]],
                                     "historical_data_end": md.dates[-1],
                                     "redundant_candidates_skipped": redundant})


def cycle(root, bars, state=None, research=None, *, launched_on=None):
    """Pure next state. Closed bar only; prospective starts after actual freeze day."""
    next_ = _new_state() if state is None else deepcopy(state)
    _validate_state(next_)
    if not isinstance(bars, dict) or set(bars) != set(ASSETS):
        raise ValueError("Missing or unexpected asset in V3 daily market snapshot")
    md = MarketData(bars)
    day = md.dates[-1]
    wall = launched_on or datetime.now(timezone.utc).date().isoformat()
    date.fromisoformat(wall)
    if day >= wall:
        raise ValueError("Source contains an unclosed or future UTC day")
    previous = next_["as_of"]
    _enqueue_research(next_, research, wall)
    if previous is not None:
        if day < previous or previous not in md.dates or _prefix(bars, previous) != next_["bars_prefix_sha256"]:
            raise ValueError("Previously observed bars changed or disappeared; preserve the last valid V3 state")
    if day != previous:
        next_["as_of"] = day
        next_["bars_prefix_sha256"] = _prefix(bars, day)
        _observe(next_, md, day, wall)
    _launch(next_, md, Path(root), wall)
    assess_pending(next_, md, wall)
    _validate_state(next_)
    _digest(next_)
    return next_


def public_report(state):
    """Public research projection without internal hashes or consumption state."""
    _validate_state(state)
    show = {k: deepcopy(v) for k, v in state.items()
            if k not in {"bars_prefix_sha256", "consumed_hypotheses", "research_queue"}}
    show["research_queue_counts"] = {
        "recorded": len(state["research_queue"]), "launched": len(state["consumed_hypotheses"]),
        "pending": len(state["research_queue"]) - len(state["consumed_hypotheses"]),
    }
    show.setdefault("research_bench", [])
    profiles = {item["id"]: item["spec"] for item in state["research_queue"]}
    for row in show["research_bench"]:
        if row["hypothesis_id"] in profiles:
            row["profile"] = deepcopy(profiles[row["hypothesis_id"]])
    show["research_queue_counts"]["evaluated"] = len(show["research_bench"])
    show["counts"] = {status: sum(r["status"] == status for r in show["robots"])
                      for status in ("observing", "provisional", "paper_validated", "archived")}
    return show


def load_state(path):
    state = _read(Path(path), None)
    if state is not None:
        _validate_state(state)
    return state


def _require_append(existing, proposed):
    if existing is None:
        return
    if existing["as_of"] is not None and (proposed["as_of"] is None or
                                          proposed["as_of"] < existing["as_of"]):
        raise ValueError("V3 state cannot move backward")
    if len(proposed["robots"]) < len(existing["robots"]):
        raise ValueError("V3 robot definitions cannot be removed")
    for field in ("generations", "decisions", "research_queue", "consumed_hypotheses"):
        if proposed[field][:len(existing[field])] != existing[field]:
            raise ValueError(f"V3 {field} cannot be rewritten")
    prior_bench = existing.get("research_bench", [])
    if proposed.get("research_bench", [])[:len(prior_bench)] != prior_bench:
        raise ValueError("V3 research_bench cannot be rewritten")
    for old, new in zip(existing["robots"], proposed["robots"]):
        if any(old[k] != new[k] for k in ("id", "historical", "historical_as_of")):
            raise ValueError("Frozen definition or historical gate cannot be rewritten")
        for field in ("history", "missed_observations"):
            if new[field][:len(old[field])] != old[field]:
                raise ValueError(f"Robot {field} cannot be rewritten")
        if old["status"] == "archived" and old != new:
            raise ValueError("Archived robot cannot be rewritten")


def save_state(path, state):
    """Validate first, then replace atomically; malformed inputs cannot truncate history."""
    _validate_state(state)
    _digest(state)
    path = Path(path)
    _require_append(load_state(path), state)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".v3-state-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
