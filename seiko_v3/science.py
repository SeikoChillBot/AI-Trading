"""Bounded V3 paper research. No network, key access, dynamic code or orders."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import re

from seiko_v3.engine import MIN_FORWARD_DAYS, MIN_FORWARD_TRADES, validate_spec

ASSETS = {"BTCUSD": "BTC", "ETHUSD": "ETH", "SOLUSD": "SOL"}
FAMILIES = {
    "trend_following": "trend", "mean_reversion": "mean_reversion",
    "breakout": "breakout", "ema_trend": "ema_trend",
    "rsi_reversal": "rsi_reversal", "volatility_gate": "volatility_gate",
    "dual_confirmation": "dual_confirmation",
}
CONFIRMATIONS = {
    "rsi_oversold", "rsi_strength", "ema_uptrend", "quiet_volatility",
    "active_volatility", "positive_momentum",
}
GOALS = {"cost_resilience", "trade_frequency", "beat_hold", "net_return", "risk_control"}
CONCLUSION = {
    "insufficient_sample": "Échantillon trop court ou trop peu de positions clôturées.",
    "fee_sensitive": "La simulation appariée aux frais doublés perd son rendement net positif.",
    "risk_stop": "L’arrêt de risque a été déclenché dans la simulation.",
    "no_activity": "Aucun ordre fictif rempli durant la fenêtre mesurée.",
    "net_loss": "Rendement net négatif dans cette simulation.",
    "below_hold": "Le témoin Hold apparié égale ou dépasse la stratégie.",
    "below_cash": "La stratégie ne dépasse pas le témoin Cash.",
    "positive_vs_controls": "Rendement simulé supérieur aux deux témoins sur la fenêtre mesurée.",
}
REGIMES = {"bullish", "bearish", "range", "high_volatility", "warmup"}
MAX_RESPONSE_AGE = timedelta(hours=12)
ID_RE = re.compile(r"[a-zA-Z0-9_-]{1,48}\Z")
TEST_PROTOCOL = {
    "controls": ["hold", "cash"],
    "cost_multiplier_stress": 2,
    "historical_window": "chronological_holdout_not_proof",
    "forward_window": "freeze_before_new_closed_observations",
    "do_not_promote": True,
}


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _array(value):
    return value if isinstance(value, (list, tuple)) else ()


def _token(value, choices, default=None):
    return value if isinstance(value, str) and value in choices else default


def _finite(value):
    if type(value) not in (int, float):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except OverflowError:
        return None


def _timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    except (ValueError, OverflowError):
        return None


def _text(value, limit=350):
    if not isinstance(value, str):
        raise ValueError("invalid_explanation")
    result = " ".join(value.split())
    if not 12 <= len(result) <= limit:
        raise ValueError("invalid_explanation")
    return result


def _identifier(spec):
    return "hyp-" + sha256(json.dumps(spec, sort_keys=True, separators=(",", ":"),
                                      allow_nan=False).encode()).hexdigest()[:20]


def _hypothesis(spec, *, source, rationale, provenance, parents=(), goal=None):
    return {
        "id": _identifier(spec), "source": source, "spec": spec,
        "rationale": rationale, "goal": goal, "parent_ids": list(parents),
        "test": {**TEST_PROTOCOL, "controls": list(TEST_PROTOCOL["controls"])},
        "provenance": provenance,
        "status": "proposed_not_tested", "paper_only": True, "real_orders": False,
    }


def _verified_provenance(proposals, status, now):
    if not proposals or not status:
        return None, "reports_missing"
    for row in (proposals, status):
        if (row.get("provider") != "gemini"
                or row.get("state") != "model_reflection_completed"
                or row.get("real_orders_enabled") is not False
                or type(row.get("used_cache")) is not bool):
            return None, "gemini_unavailable"
    if (proposals.get("source") != "gemini_generate_content"
            or proposals.get("live_strategy_changes_enabled") is not False
            or status.get("automatic_promotion_enabled") is not False):
        return None, "unverified_source"
    call = _timestamp(proposals.get("model_last_called_at"))
    generated = _timestamp(proposals.get("generated_at"))
    if (call is None or generated is None or not call <= generated <= now
            or call != _timestamp(status.get("model_last_called_at"))
            or generated != _timestamp(status.get("generated_at"))
            or proposals["used_cache"] != status["used_cache"]):
        return None, "inconsistent_timestamps_or_cache"
    if now - call > MAX_RESPONSE_AGE:
        return None, "expired_gemini_response"
    return {
        "provider": "gemini", "provider_source": "gemini_generate_content",
        "model_called_at": call.isoformat(), "report_generated_at": generated.isoformat(),
        "used_cache": proposals["used_cache"],
        "translation": "declarative_parameters_compiled_to_v3_not_gemini_execution",
    }, None


def _compile(raw):
    if not isinstance(raw, dict):
        raise ValueError("invalid_strategy")
    allowed = {"asset", "logic", "lookback_days", "threshold_pct", "max_hold_days",
               "rationale", "confirmations"}
    if not raw.keys() <= allowed:
        raise ValueError("unknown_strategy_field")
    logic = _token(raw.get("logic"), FAMILIES)
    asset = _token(raw.get("asset"), ASSETS)
    window = raw.get("lookback_days")
    horizon = raw.get("max_hold_days")
    threshold = _finite(raw.get("threshold_pct"))
    if logic is None:
        raise ValueError("unsupported_logic")
    if (asset is None or type(window) is not int or window not in (10, 20, 40)
            or type(horizon) is not int or horizon not in (1, 3, 7)
            or threshold not in (0.5, 1, 2)):
        raise ValueError("parameters_outside_reviewed_grid")
    gates = raw.get("confirmations", [])
    if (not isinstance(gates, list) or len(gates) > 2
            or any(_token(gate, CONFIRMATIONS) is None for gate in gates)
            or len(set(gates)) != len(gates)
            or {"quiet_volatility", "active_volatility"} <= set(gates)
            or {"rsi_oversold", "rsi_strength"} <= set(gates)
            or logic == "dual_confirmation" and len(gates) != 2):
        raise ValueError("unsupported_confirmation")
    spec = {"family": FAMILIES[logic], "assets": [ASSETS[asset]],
            "lookback": window, "threshold": threshold / 100,
            "max_hold_days": horizon, "rebalance_days": 1}
    if gates:
        spec["confirmations"] = sorted(gates)
    return validate_spec(spec), _text(raw.get("rationale"))


def _findings(robots):
    """Only matched observations; attribution tags are descriptive, not causal."""
    rows = []
    for robot in _array(robots)[:128]:
        robot = _mapping(robot)
        robot_id = robot.get("id")
        if not isinstance(robot_id, str) or not ID_RE.fullmatch(robot_id):
            continue
        spec = _mapping(robot.get("spec"))
        forward = _mapping(robot.get("latest") or robot.get("forward") or robot.get("assessment"))
        historical = _mapping(robot.get("historical"))
        if forward:
            comparison = forward
            kind = "prospective_paper"
        else:
            comparison = _mapping(historical.get("holdout"))
            kind = "historical_holdout_not_proof"
        if not comparison:
            continue
        comparison = _mapping(comparison.get("results") or comparison.get("comparison")) or comparison
        result = _mapping(comparison.get("strategy"))
        stress = _mapping(comparison.get("stress"))
        net = _metric(result, "net_pct", "return_pct", "net_return_pct")
        stressed = _metric(stress, "net_pct", "return_pct", "net_return_pct")
        excess_hold = _metric(comparison, "excess_vs_hold_pct_points", "excess_vs_hold_points")
        excess_cash = _metric(comparison, "excess_vs_cash_pct_points", "excess_vs_cash_points")
        trades = result.get("closed_trades", result.get("closed_roundtrips", result.get("closed")))
        bars = result.get("days", result.get("observations", comparison.get("observations",
                                                                             forward.get("observations"))))
        diagnostics = _mapping(comparison.get("diagnostics"))
        sample_min = (MIN_FORWARD_DAYS, MIN_FORWARD_TRADES) if forward else (90, 3)
        tags = []
        if (type(bars) is not int or bars < sample_min[0]
                or type(trades) is not int or trades < sample_min[1]):
            tags.append("insufficient_sample")
        if result.get("stopped") is True or stress.get("stopped") is True:
            tags.append("risk_stop")
        if type(result.get("filled_orders")) is int and result["filled_orders"] == 0:
            tags.append("no_activity")
        if net is not None and stressed is not None and net > 0 >= stressed:
            tags.append("fee_sensitive")
        if net is not None and net < 0:
            tags.append("net_loss")
        if excess_hold is not None and excess_hold <= 0:
            tags.append("below_hold")
        if excess_cash is not None and excess_cash <= 0:
            tags.append("below_cash")
        if all(x is not None and x > 0 for x in (net, excess_hold, excess_cash)):
            tags.append("positive_vs_controls")
        rows.append({
            "robot_id": robot_id, "scope": kind,
            "family": _token(spec.get("family"), ("ensemble", "rotation", "momentum",
                                                    *FAMILIES.values())),
            "assets": [x for x in _array(spec.get("assets"))[:3]
                       if _token(x, ASSETS.values()) is not None],
            "net_pct": net, "double_fee_net_pct": stressed,
            "excess_vs_hold_points": excess_hold, "excess_vs_cash_points": excess_cash,
            "drawdown_pct": _metric(result, "max_drawdown_pct", "drawdown_pct"),
            "fees": _metric(result, "fees_paid", "fees_paid_usd", "fees_usd", "fees"),
            "turnover_pct": _metric(result, "turnover_pct"),
            "worst_regime": _token(diagnostics.get("worst_regime"), REGIMES),
            "best_regime": _token(diagnostics.get("best_regime"), REGIMES),
            "observations": bars if type(bars) is int and 0 <= bars <= 100_000 else None,
            "closed_trades": trades if type(trades) is int and 0 <= trades <= 100_000 else None,
            "tags": tags, "diagnostics": [CONCLUSION[tag] for tag in tags],
            "causal_claim": False,
        })
    return rows


def _metric(row, *keys):
    for key in keys:
        v = _finite(row.get(key))
        if v is not None and -1e9 <= v <= 1e9:
            return round(v, 6)
    return None


def _fallback(findings, robots):
    """Finite deterministic grid, prioritizing lower turnover when fees hurt."""
    sensitive = any("fee_sensitive" in row["tags"] for row in findings)
    by_id = {_mapping(r).get("id"): _mapping(r) for r in _array(robots)[:128]
             if isinstance(_mapping(r).get("id"), str)}
    # Vary just one knob for informative comparison when a prior trial identifies
    # a cost sensitivity. Do not select or refit this on the prospective window.
    for finding in findings:
        if "fee_sensitive" not in finding["tags"]:
            continue
        robot_id = finding["robot_id"]
        try:
            parent = validate_spec(by_id.get(robot_id, {}).get("spec"))
        except ValueError:
            continue
        if parent["family"] in {"hold", "cash"} or parent["rebalance_days"] >= 14:
            continue
        variant = {**parent, "rebalance_days": min(14, parent["rebalance_days"] * 2)}
        yield _hypothesis(variant, source="local_fallback", parents=[robot_id],
                          rationale="Comparer au parent sur une nouvelle fenêtre, avec seule la fréquence de revue modifiée.",
                          provenance={"provider": None, "used_cache": False},
                          goal="cost_resilience")
    assets = sorted(ASSETS.values())
    for i, asset in enumerate(assets):
        if sensitive:
            family, window, period = "trend", (30, 40, 60)[i], 7
            rationale = "Tester si une fréquence de revue plus faible conserve le résultat après frais doublés."
            goal = "cost_resilience"
        else:
            family, window, period = ("trend", "breakout", "mean_reversion")[i], (20, 40, 30)[i], 3
            rationale = "Tester une règle locale figée face aux témoins Hold et Cash et aux frais doublés."
            goal = "net_return"
        spec = {"family": family, "assets": [asset], "lookback": window,
                "threshold": (0.005, 0.01, 0.02)[i], "max_hold_days": 21,
                "rebalance_days": period}
        parents = [row["robot_id"] for row in findings if
                   asset in row["assets"] and sensitive and "fee_sensitive" in row["tags"]][:1]
        yield _hypothesis(validate_spec(spec), source="local_fallback", rationale=rationale,
                          provenance={"provider": None, "used_cache": False},
                          parents=parents, goal=goal)


def proposal_memory(state):
    """Do not present an exact recorded hypothesis as a new idea again.

    This is proposal deduplication only: positive, negative and unassessed ideas
    remain in the append-only queue and retain their original selection rules.
    """
    ids = set(state.get("consumed_hypotheses", ()))
    ids.update(row["id"] for row in state.get("research_queue", ()))
    ids.update(row["hypothesis_id"] for row in state.get("research_bench", ()))
    return ids


def research_cycle(proposals, status, robots=(), *, now=None, previous_ids=()):
    """Compile safe, unvalidated ideas from the existing report or local fallback."""
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("UTC reference time required")
    proposals, status = _mapping(proposals), _mapping(status)
    findings = _findings(robots)
    provenance, reason = _verified_provenance(proposals, status, now)
    seen = {key for key in previous_ids if isinstance(key, str)}
    ideas, rejections = [], []
    if provenance:
        tasks, designs = proposals.get("research_tasks", []), proposals.get("strategy_designs", [])
        if not (isinstance(tasks, list) and isinstance(designs, list)
                and len(tasks) <= 2 and len(designs) <= 2):
            rejections.append({"kind": "report", "reason": "invalid_proposal_count"})
            tasks = designs = []
        for category, entries in (("research_task", tasks), ("strategy_design", designs)):
            for position, entry in enumerate(entries):
                try:
                    goal = None
                    if category == "research_task":
                        if not isinstance(entry, dict) or set(entry) != {
                                "asset", "goal", "hypothesis", "rejection_rule", "strategy"}:
                            raise ValueError("invalid_structured_task")
                        raw = _mapping(entry["strategy"])
                        goal = _token(entry["goal"], GOALS)
                        if entry["asset"] != raw.get("asset") or goal is None:
                            raise ValueError("invalid_task_scope")
                        rationale = _text(entry["hypothesis"])
                        # Preserve for display only. It never replaces controls.
                        rejection_rule = _text(entry["rejection_rule"])
                    else:
                        raw = entry
                    spec, explanation = _compile(raw)
                    idea = _hypothesis(spec, source="gemini_structured",
                                       rationale=rationale if goal else explanation,
                                       provenance={**provenance, "kind": category}, goal=goal)
                    if goal:
                        idea["model_rejection_rule"] = rejection_rule
                    if idea["id"] in seen:
                        raise ValueError("already_seen")
                    seen.add(idea["id"])
                    ideas.append(idea)
                except ValueError as exc:
                    rejections.append({"kind": category, "index": position, "reason": str(exc)})
    if not ideas:
        for idea in _fallback(findings, robots):
            if idea["id"] not in seen:
                ideas.append(idea)
                seen.add(idea["id"])
            if len(ideas) >= 3:
                break
    return {
        "schema": 1, "paper_only": True, "real_orders": False,
        "generated_at": now.astimezone(timezone.utc).isoformat(),
        "provider": "gemini" if provenance else "local",
        "state": ("gemini_hypotheses_available" if any(idea["source"] == "gemini_structured" for idea in ideas)
                  else "local_fallback" if ideas else "no_new_compatible_hypotheses"),
        "availability_reason": reason, "model_called_at": provenance["model_called_at"] if provenance else None,
        "used_cache": provenance["used_cache"] if provenance else False,
        "hypotheses": ideas, "findings": findings, "rejections": rejections,
    }


def _bench_context(rows, latest_hypotheses=()):
    """Recent training diagnostics only; never export IDs or free-form strings."""
    # The previously deployed report may not have a projected profile yet.
    recent = {h["id"]: h.get("spec") for h in _array(latest_hypotheses)[:4]
              if isinstance(h, dict) and isinstance(h.get("id"), str)}
    observations = []
    for item in reversed(_array(rows)[-64:]):
        row = _mapping(item)
        if row.get("classification") != "training_diagnostic_only":
            continue
        family = _token(row.get("family"), (*FAMILIES.values(), "ensemble", "rotation", "momentum"))
        source = _token(row.get("source"), ("gemini_structured", "local_fallback"))
        assets = _array(row.get("assets"))
        if (family is None or source is None or not 1 <= len(assets) <= 3
                or any(not _token(asset, ASSETS.values()) for asset in assets)
                or len(set(assets)) != len(assets)):
            continue
        try:
            first, last, evaluated = (date.fromisoformat(row[k]) for k in (
                "first_day", "last_day", "evaluated_on"))
        except (KeyError, TypeError, ValueError):
            continue
        days = row.get("days")
        if type(days) is not int or days != (last - first).days + 1 or not 30 <= days <= 120 or last >= evaluated:
            continue
        numbers = {k: _metric(row, k) for k in (
            "net_pct", "double_fee_net_pct", "hold_net_pct", "cash_net_pct", "drawdown_pct")}
        if any(value is None for value in numbers.values()):
            continue
        closed, fills = row.get("closed_trades"), row.get("filled_orders")
        if not (type(closed) is int and type(fills) is int and 0 <= closed <= fills <= 10_000):
            continue
        matches = []
        for match in _array(row.get("redundant_with"))[:32]:
            match = _mapping(match)
            overlap, corr = match.get("overlap_days"), _metric(match, "correlation")
            identical = match.get("identical_path") is True
            if (match.get("redundant") is True and type(overlap) is int and 30 <= overlap <= days
                    and (identical or (corr is not None and .98 <= corr <= 1))):
                matches.append({"overlap_days": overlap,
                                "correlation": corr if corr is not None and -1 <= corr <= 1 else None,
                                "identical_path": identical})
        net, stress = numbers["net_pct"], numbers["double_fee_net_pct"]
        tags = [label for rule, label in (
            (net < 0, "net_loss"), (stress <= 0, "nonpositive_double_fee"),
            (net > 0 >= stress, "positive_lost_at_double_fee"),
            (net <= numbers["hold_net_pct"], "below_or_equal_hold"),
            (net <= numbers["cash_net_pct"], "below_or_equal_cash"),
            (fills == 0, "no_fills"), (fills > 0 and closed == 0, "no_round_trips"),
            (bool(matches), "redundant_path"),
        ) if rule]
        profile = {}
        try:
            hid = row.get("hypothesis_id")
            backup = recent.get(hid) if isinstance(hid, str) else None
            spec = validate_spec(row.get("profile", backup))
        except ValueError:
            pass
        else:
            if spec["family"] == family and spec["assets"] == sorted(assets):
                profile = {k: spec[k] for k in (
                    "lookback", "threshold", "max_hold_days", "rebalance_days", "max_allocation")}
                profile["confirmations"] = spec.get("confirmations", [])
        observations.append({"family": family, "assets": list(assets), "source": source,
                             "first_day": first.isoformat(), "last_day": last.isoformat(),
                             "days": days, "closed_trades": closed, "filled_orders": fills,
                             "tags": tags, "profile": profile, **numbers,
                             "stress_delta_pct_points": round(stress - net, 6),
                             "strongest_redundancy": max(matches, default=None, key=lambda x: (
                                 x["identical_path"], x["correlation"] or 0, x["overlap_days"]))})
    # Prioritize the model's own recent work, retain up to two local comparison cases.
    own = [r for r in observations if r["source"] == "gemini_structured"]
    local = [r for r in observations if r["source"] == "local_fallback"]
    return {"scope": "training_diagnostic_only", "not_validation_or_promotion": True,
            "causal_claim": False, "cases": len(observations),
            "diagnostic_counts": dict(sorted(Counter(tag for r in observations for tag in r["tags"]).items())),
            "observations": own[:8 - min(len(local), 2)] + local[:max(2, 8 - len(own))]}


def _known_designs(robots, bench):
    """Exact compatible genomes, independent of the eight diagnostic examples.

    Only canonical, bounded compiler-compatible parameters are exported. No IDs,
    private strings, results, or forward-performance selection enter this list.
    """
    reverse_families = {value: key for key, value in FAMILIES.items()}

    def safe_design(raw):
        try:
            spec = validate_spec(raw)
        except (ValueError, TypeError, RecursionError):
            return None
        if (spec["family"] not in reverse_families or len(spec["assets"]) != 1
                or spec["lookback"] not in (10, 20, 40)
                or spec["threshold"] not in (.005, .01, .02)
                or spec["max_hold_days"] not in (1, 3, 7)
                or spec["rebalance_days"] != 1 or spec["max_allocation"] != .5
                or len(spec.get("confirmations", [])) > 2
                or any(c not in CONFIRMATIONS for c in spec.get("confirmations", []))):
            return None
        return {"asset": spec["assets"][0] + "USD", "logic": reverse_families[spec["family"]],
                "lookback_days": spec["lookback"], "threshold_pct": round(spec["threshold"] * 100, 4),
                "max_hold_days": spec["max_hold_days"], "confirmations": spec.get("confirmations", [])}

    def unique(rows):
        out, seen = [], set()
        for row in rows:
            design = safe_design(row)
            if design is not None:
                key = json.dumps(design, sort_keys=True, separators=(",", ":"), allow_nan=False)
                if key not in seen:
                    seen.add(key)
                    out.append(design)
        return out

    active = unique(_mapping(r).get("spec") for r in _array(robots)[:128])
    tested = unique(_mapping(r).get("profile") for r in _array(bench)[-128:]
                    if _mapping(r).get("classification") == "training_diagnostic_only")
    return {"scope": "exact_compiler_compatible_designs_not_recommendations",
            "active": active, "tested": tested}


def feedback_context(path):
    """Bounded numeric/enum V3 observations for the existing Gemini request."""
    try:
        # Keep the optional context bounded even if a report is corrupt/oversize.
        with Path(path).open("rb") as stream:
            raw = stream.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            return {}
        root = json.loads(raw)
    except (OSError, UnicodeError, ValueError, RecursionError):
        return {}
    if (not isinstance(root, dict) or root.get("paper_only") is not True
            or root.get("real_orders") is not False):
        return {}
    science = _mapping(root.get("science") or root.get("research"))
    original = _array(science.get("findings")) or _findings(root.get("robots"))
    observations = []
    counts = Counter()
    for row in original[:128]:
        row = _mapping(row)
        scope = _token(row.get("scope"), ("prospective_paper", "historical_holdout_not_proof"))
        if scope is None:
            continue
        tags = sorted({_token(tag, CONCLUSION) for tag in _array(row.get("tags"))[:8]} - {None})
        counts.update(tags)
        observations.append({
            "scope": scope, "family": _token(row.get("family"),
                                             (*FAMILIES.values(), "ensemble", "rotation", "momentum")),
            "assets": [x for x in _array(row.get("assets"))[:3] if _token(x, ASSETS.values())],
            "tags": tags,
            "worst_regime": _token(row.get("worst_regime"), REGIMES),
            "best_regime": _token(row.get("best_regime"), REGIMES),
            **{metric: _metric(row, metric) for metric in (
                "net_pct", "double_fee_net_pct", "excess_vs_hold_points",
                "excess_vs_cash_points", "drawdown_pct", "turnover_pct", "observations", "closed_trades")},
        })
    legacy = _mapping(root.get("continuity"))
    preserved = []
    if legacy.get("paper_only") is True and legacy.get("real_orders") is False:
        for item in _array(legacy.get("tracks"))[:36]:
            row = _mapping(item)
            asset = _token(row.get("asset"), ASSETS)
            logic = _token(row.get("logic"), FAMILIES)
            if asset is None or logic is None:
                continue
            preserved.append({"asset": ASSETS[asset], "family": FAMILIES[logic],
                **{k:_metric(row,k) for k in ("net_pct","hold_net_pct","excess_vs_hold_points","observed_days","closed_trades","max_drawdown_pct")}})
    bench = _bench_context(root.get("research_bench"), science.get("hypotheses"))
    if not observations and not preserved and not bench["cases"]:
        return {}
    # Rank by sample size for concise context, not by profitability.
    observations.sort(key=lambda row: (
        row["scope"] != "prospective_paper", -(row["observations"] or 0)))
    return {
        "paper_only": True, "causal_claim": False, "cases": len(observations),
        "diagnostic_counts": dict(sorted(counts.items())),
        "observations": observations[:8],
        "training_bench": bench,
        "known_designs": _known_designs(root.get("robots"), root.get("research_bench")),
        "legacy_prospective_research": {
            "scope": "original_paper_protocol_not_v3_validated", "count": len(preserved),
            "positive_active": sum((x["net_pct"] or 0)>0 and (x["closed_trades"] or 0)>0 for x in preserved),
            "positive_not_beating_hold": sum((x["net_pct"] or 0)>0 and (x["excess_vs_hold_points"] or 0)<0 for x in preserved),
            "double_fee_evidence_available": False,
            "observations": sorted(preserved,key=lambda x:(-(x["closed_trades"] or 0),-(x["observed_days"] or 0)))[:6],
        },
    }
