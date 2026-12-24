from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from seiko_v3.science import feedback_context, proposal_memory, research_cycle


NOW = datetime(2026, 12, 11, 20, tzinfo=timezone.utc)
DESIGN = {"asset": "BTCUSD", "logic": "volatility_gate", "lookback_days": 20,
          "threshold_pct": 1, "max_hold_days": 3,
          "rationale": "Vérifier la résistance aux frais selon la volatilité.",
          "confirmations": ["quiet_volatility"]}


def reports(*designs, cache=False, age=timedelta(hours=1), tasks=()):
    call = (NOW - age).isoformat()
    publication = NOW.isoformat() if cache else call
    common = {"provider": "gemini", "state": "model_reflection_completed",
              "used_cache": cache, "real_orders_enabled": False,
              "generated_at": publication, "model_last_called_at": call}
    return ({**common, "source": "gemini_generate_content", "live_strategy_changes_enabled": False,
             "strategy_designs": list(designs), "research_tasks": list(tasks)},
            {**common, "automatic_promotion_enabled": False})


def sample_robot():
    return {
        "id": "test-robot", "spec": {"family": "trend", "assets": ["BTC"]},
        "latest": {"results": {
            "strategy": {"net_pct": 2, "days": 120, "closed_trades": 12,
                         "drawdown_pct": 4.1, "fees_paid_usd": 3.2},
            "stress": {"net_pct": -1},
            "excess_vs_hold_pct_points": 1, "excess_vs_cash_pct_points": 2,
        }},
    }


def bench_row():
    return {
        "hypothesis_id": "id-not-in-feedback", "family": "rsi_reversal",
        "source": "gemini_structured", "assets": ["ETH"],
        "classification": "training_diagnostic_only", "days": 120,
        "evaluated_on": "2026-12-12", "first_day": "2026-05-15", "last_day": "2026-09-11",
        "net_pct": -7.27447599, "double_fee_net_pct": -10.51493567,
        "hold_net_pct": 8.25317867, "cash_net_pct": 0, "drawdown_pct": 7.62400401,
        "closed_trades": 16, "filled_orders": 32, "rationale": "private-data-never-send",
        "profile": {"family": "rsi_reversal", "assets": ["ETH"], "lookback": 10,
                    "max_hold_days": 1, "confirmations": ["rsi_oversold"]},
        "redundant_with": [{"robot_id": "id-not-in-feedback", "overlap_days": 120,
                            "correlation": .99792112, "identical_path": False, "redundant": True}],
    }


class ScienceTests(unittest.TestCase):
    def test_exact_grid_and_gemini_provenance(self):
        proposal, status = reports(DESIGN, cache=True)
        study = research_cycle(proposal, status, now=NOW)
        idea, = study["hypotheses"]
        self.assertEqual(study["state"], "gemini_hypotheses_available")
        self.assertEqual(idea["source"], "gemini_structured")
        self.assertEqual(idea["spec"]["family"], "volatility_gate")
        self.assertEqual(idea["spec"]["confirmations"], ["quiet_volatility"])
        self.assertEqual(idea["spec"]["threshold"], .01)
        self.assertTrue(idea["provenance"]["used_cache"])
        self.assertTrue(idea["test"]["do_not_promote"])
        self.assertEqual(idea["test"]["controls"], ["hold", "cash"])
        self.assertEqual(idea["test"]["cost_multiplier_stress"], 2)

    def test_structured_task_retains_but_cannot_replace_rules(self):
        task = {"asset": "BTCUSD", "goal": "cost_resilience",
                "hypothesis": "Réduire les coûts observés dans les fenêtres appariées.",
                "rejection_rule": "Rejeter après comparaison simple et au double-coût.",
                "strategy": DESIGN}
        proposal, status = reports(DESIGN, tasks=[task])
        study = research_cycle(proposal, status, now=NOW)
        idea, = study["hypotheses"]
        self.assertEqual(idea["provenance"]["kind"], "research_task")
        self.assertEqual(idea["goal"], "cost_resilience")
        self.assertEqual(study["rejections"][0]["reason"], "already_seen")
        self.assertIn("model_rejection_rule", idea)
        self.assertTrue(idea["test"]["do_not_promote"])

    def test_missing_stale_future_or_mismatched_response_falls_back(self):
        pairs = [({}, {}), reports(DESIGN, cache=True, age=timedelta(hours=13)),
                 reports(DESIGN, age=timedelta(minutes=-1))]
        proposal, status = reports(DESIGN)
        pairs.append((proposal, {**status, "used_cache": True}))
        for proposal, status in pairs:
            with self.subTest(proposal=proposal.get("generated_at")):
                study = research_cycle(proposal, status, now=NOW)
                self.assertEqual(study["provider"], "local")
                self.assertEqual(study["state"], "local_fallback")
                self.assertTrue(all(x["source"] == "local_fallback"
                                    for x in study["hypotheses"]))

    def test_invalid_fields_and_conflicting_conditions_are_rejected(self):
        bad = [{**DESIGN, "code": "arbitrary bytes"},
               {**DESIGN, "threshold_pct": True},
               {**DESIGN, "threshold_pct": float("nan")},
               {**DESIGN, "confirmations": ["quiet_volatility", "active_volatility"]},
               {**DESIGN, "confirmations": [{}]},
               {**DESIGN, "logic": ["volatility_gate"]}]
        for design in bad:
            proposal, status = reports(design)
            study = research_cycle(proposal, status, now=NOW)
            self.assertTrue(study["rejections"])
            self.assertTrue(all(x["source"] == "local_fallback"
                                for x in study["hypotheses"]))

    def test_deduplication_across_cycles(self):
        proposal, status = reports(DESIGN)
        first = research_cycle(proposal, status, now=NOW)
        second = research_cycle(proposal, status, now=NOW, previous_ids=[first["hypotheses"][0]["id"]])
        self.assertEqual(second["rejections"][0]["reason"], "already_seen")
        self.assertTrue(all(x["source"] == "local_fallback" for x in second["hypotheses"]))

    def test_fee_diagnostic_and_deterministic_low_turnover_fallback(self):
        first = research_cycle({}, {}, [sample_robot()], now=NOW)
        second = research_cycle({}, {}, [sample_robot()], now=NOW)
        self.assertEqual(first, second)
        finding, = first["findings"]
        self.assertIn("fee_sensitive", finding["tags"])
        self.assertNotIn("insufficient_sample", finding["tags"])
        self.assertFalse(finding["causal_claim"])
        self.assertEqual(first["hypotheses"][0]["spec"]["rebalance_days"], 6)
        self.assertEqual(first["hypotheses"][0]["parent_ids"], ["test-robot"])

    def test_feedback_only_exports_enum_and_numeric_observations(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            self.assertEqual(feedback_context(path), {})
            report = {"paper_only": True, "real_orders": False, "robots": [sample_robot()]}
            path.write_text(json.dumps(report), encoding="utf-8")
            self.assertEqual(feedback_context(path)["diagnostic_counts"]["fee_sensitive"], 1)
            science = research_cycle({}, {}, [sample_robot()], now=NOW)
            science["findings"][0]["diagnostics"] = ["private-data-never-send"]
            science["findings"][0]["family"] = "private-data-never-send"
            science["findings"][0]["net_pct"] = "private-data-never-send"
            path.write_text(json.dumps({**report, "science": science}), encoding="utf-8")
            self.assertNotIn("private-data-never-send", json.dumps(feedback_context(path)))
            path.write_text(json.dumps({**report, "real_orders": True}), encoding="utf-8")
            self.assertEqual(feedback_context(path), {})

    def test_legacy_continuity_feedback_is_bounded_and_not_qualification(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"status.json"
            path.write_text(json.dumps({"paper_only":True,"real_orders":False,"robots":[sample_robot()],
                "continuity":{"paper_only":True,"real_orders":False,"tracks":[{"asset":"ETHUSD","logic":"mean_reversion","net_pct":2.95,"hold_net_pct":7.09,"excess_vs_hold_points":-4.14,"observed_days":5,"closed_trades":2,"rationale":"do-not-forward-raw-text"}]}}))
            l=feedback_context(path)["legacy_prospective_research"]
            self.assertEqual(l["positive_active"],1)
            self.assertEqual(l["positive_not_beating_hold"],1)
            self.assertFalse(l["double_fee_evidence_available"])
            self.assertNotIn("do-not-forward-raw-text",json.dumps(l))

    def test_training_feedback_bounds_and_keeps_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            row = bench_row()
            path.write_text(json.dumps({"paper_only": True, "real_orders": False,
                "research_bench": [row] * 100 + [
                    {**row, "days": True}, {**row, "net_pct": float("inf")},
                    {**row, "family": "private-data-never-send"},
                    {**row, "classification": "paper_qualified"}]}))
            value = feedback_context(path)["training_bench"]
            self.assertEqual(value["scope"], "training_diagnostic_only")
            self.assertTrue(value["not_validation_or_promotion"])
            self.assertEqual(value["cases"], 60)
            self.assertEqual(len(value["observations"]), 8)
            example = value["observations"][0]
            self.assertIn("redundant_path", example["tags"])
            self.assertIn("net_loss", example["tags"])
            self.assertEqual(example["profile"]["lookback"], 10)
            self.assertEqual(example["strongest_redundancy"]["correlation"], .997921)
            self.assertNotIn("private-data-never-send", json.dumps(value))
            self.assertNotIn("id-not-in-feedback", json.dumps(value))

    def test_previous_publication_can_supply_current_matching_profile(self):
        row = bench_row()
        profile = row.pop("profile")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            path.write_text(json.dumps({"paper_only": True, "real_orders": False,
                "research_bench": [row], "science": {"hypotheses": [
                    {"id": row["hypothesis_id"], "spec": profile, "rationale": "not exported"}]}}))
            example = feedback_context(path)["training_bench"]["observations"][0]
            self.assertEqual(example["profile"]["max_hold_days"], 1)
            self.assertNotIn("not exported", json.dumps(example))

    def test_exact_failed_or_redundant_profile_not_reproposed(self):
        p, s = reports(DESIGN)
        first = research_cycle(p, s, now=NOW)
        hid = first["hypotheses"][0]["id"]
        poor = {**bench_row(), "hypothesis_id": hid}
        state = {"research_bench": [poor]}
        second = research_cycle(p, s, now=NOW, previous_ids=proposal_memory(state))
        self.assertEqual(second["rejections"][0]["reason"], "already_seen")
        self.assertEqual(proposal_memory({"research_bench": [{**poor, "net_pct": 5}]}), {hid})
        self.assertIn(hid, proposal_memory({"research_bench": [
            {**poor, "net_pct": 5, "redundant_with": []}]}))

    def test_recorded_positive_pending_and_consumed_ideas_are_not_new(self):
        from copy import deepcopy
        from seiko_v3.lifecycle import _new_state, _enqueue_research, _proposals
        state = _new_state()
        first = research_cycle({}, {}, now=NOW)
        _enqueue_research(state, first, "2026-12-11")
        queued = {h["id"] for h in state["research_queue"]}
        self.assertTrue(queued)
        known = next(iter(queued))
        state["research_bench"] = [{**bench_row(), "hypothesis_id": known,
                                    "net_pct": 5, "redundant_with": []}]
        state["consumed_hypotheses"] = ["previously-consumed"]
        before = deepcopy(state)
        old_pool = list(_proposals(state, [], "explore"))
        memory = proposal_memory(state)
        self.assertEqual(memory, queued | {"previously-consumed"})
        second = research_cycle({}, {}, now=NOW, previous_ids=memory)
        self.assertEqual(second["state"], "no_new_compatible_hypotheses")
        self.assertEqual(second["hypotheses"], [])
        self.assertEqual(state, before)
        self.assertEqual(list(_proposals(state, [], "explore")), old_pool)
        self.assertTrue(any(row[3] == known for row in old_pool))

    def test_known_designs_include_active_exact_profiles_without_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            design = {"family": "volatility_gate", "assets": ["BTC"],
                      "lookback": 20, "threshold": .01, "max_hold_days": 3,
                      "rebalance_days": 1, "max_allocation": .5,
                      "confirmations": ["quiet_volatility"]}
            active = {**sample_robot(), "id": "secret-robot-id", "spec": design}
            bad = {**active, "spec": {**design, "extra": "never-export-this"}}
            test = {**bench_row(), "profile": {**design, "family": "rsi_reversal",
                    "assets": ["ETH"], "confirmations": ["rsi_oversold"]}}
            path.write_text(json.dumps({"paper_only": True, "real_orders": False,
                "robots": [active, active, bad], "research_bench": [test] * 60}), encoding="utf-8")
            known = feedback_context(path)["known_designs"]
            self.assertEqual(len(known["active"]), 1)
            exact = known["active"][0]
            self.assertEqual(exact, {k: v for k, v in DESIGN.items() if k != "rationale"})
            self.assertEqual(len(known["tested"]), 1)
            self.assertNotIn("secret-robot-id", json.dumps(known))
            self.assertNotIn("never-export-this", json.dumps(known))


    def test_feedback_included_in_existing_gemini_request_only(self):
        from research import ai_reflection
        reply = {"summary": "Analyse structurée, sans affirmation de gain.",
                 "experiments": [], "bot_adjustments": [], "scenario_proposals": [],
                 "desk_notes": [], "strategy_designs": [], "research_tasks": []}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            path.write_text(json.dumps({"paper_only": True, "real_orders": False,
                                        "robots": [sample_robot()], "research_bench": [bench_row()]}), encoding="utf-8")
            with patch.object(ai_reflection, "V3_REPORT", path), patch.object(
                    ai_reflection, "_gemini_post_with_503_backoff") as post:
                post.return_value.json.return_value = {"candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(reply)}]}}]}
                ai_reflection.run_gemini("test-only-not-a-real-key", {}, {"assets": [{"asset": "BTCUSD"}]})
                post.assert_called_once()
                payload = post.call_args.kwargs["json"]
                prompt = payload["contents"][0]["parts"][0]["text"]
                self.assertIn("seiko_v3_scientific_evidence", prompt)
                self.assertIn("training_diagnostic_only", prompt)
                self.assertIn("Ne répète pas", payload["systemInstruction"]["parts"][0]["text"])
                self.assertNotIn("test-only-not-a-real-key", prompt)


if __name__ == "__main__":
    unittest.main()
