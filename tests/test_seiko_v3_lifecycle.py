from collections import Counter
from copy import deepcopy
import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from seiko_v3.lifecycle import cycle, load_state, public_report, save_state


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        # Keep small-cohort unit scenarios; production capacity has an
        # integration regression below against the intact deployed state.
        self.addCleanup(patch.stopall)
        patch("seiko_v3.lifecycle.ROSTER_SIZE", 10).start()
        self.dir = TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.day0 = date(2024, 1, 1)
        self.bars = {asset: [[self.day(i), 100.0 + j + i / 10, 100.1 + j + i / 10]
                             for i in range(510)]
                             for j, asset in enumerate(("BTC", "ETH", "SOL"))}

    def day(self, i):
        return (self.day0 + timedelta(days=i)).isoformat()

    def tick(self, i, state=None, research=None, *, clock=None):
        rows = {a: series[:i + 1] for a, series in self.bars.items()}
        return cycle(self.root, rows, state, research, launched_on=self.day(i + 1 if clock is None else clock))

    def test_expansion_on_same_cutoff_preserves_deployed_state_and_uses_train_only(self):
        root = Path(__file__).resolve().parents[1]
        source = root / "state" / "seiko_v3"
        bars = json.loads((source / "bars.json").read_text())
        previous = json.loads((source / "roster.json").read_text())
        source_day = next(iter(bars.values()))[-1][0]
        wall = (date.fromisoformat(source_day) + timedelta(days=1)).isoformat()
        with patch("seiko_v3.lifecycle.ROSTER_SIZE", 30):
            expanded = cycle(root, bars, previous, launched_on=wall)
        n = len(previous["robots"])
        self.assertEqual(expanded["robots"][:n], previous["robots"])
        self.assertEqual(expanded["as_of"], previous["as_of"])
        self.assertEqual(expanded["generations"][:len(previous["generations"])], previous["generations"])
        active = [r for r in expanded["robots"] if r["status"] != "archived"]
        self.assertEqual(len(active), 30)
        self.assertGreaterEqual(len({a for r in active for a in r["spec"]["assets"]}), 3)
        new = expanded["robots"][n:]
        if new:
            self.assertEqual(Counter(r["origin"] for r in active), {"improve": 15, "combine": 9, "explore": 6})
        for robot in new:
            self.assertEqual(robot["history"], [])
            self.assertEqual(robot["launched_after"], wall)
            training = robot["historical"]["selection_train"]
            assert training["closed_trades"] > 0
            self.assertLess(training["last_day"], robot["historical"]["holdout"]["strategy"]["start"])

    def test_perturbing_holdout_changes_scores_not_selection(self):
        original = self.tick(420)
        for series in self.bars.values():
            for i in range(331, 421):
                series[i][1] *= 1 + .2 * (-1) ** i
                series[i][2] *= 1 - .2 * (-1) ** i
        altered = self.tick(420)
        self.assertEqual([r["id"] for r in original["robots"]], [r["id"] for r in altered["robots"]])
        self.assertNotEqual([r["historical"] for r in original["robots"]],
                            [r["historical"] for r in altered["robots"]])

    def test_seed_is_deterministic_and_not_validated(self):
        state = self.tick(370)
        replay = self.tick(370)
        self.assertEqual(state, replay)
        self.assertEqual(state["generations"][0]["allocation"], {"improve": 5, "combine": 3, "explore": 2})
        self.assertEqual(len(state["robots"]), 10)
        self.assertTrue(all(not r["history"] and r["status"] == "observing" for r in state["robots"]))
        self.assertFalse(state["real_orders"])
        self.assertEqual(state["capital_real"], 0)

    def test_launch_day_and_idempotent_taking_next_observation(self):
        state = self.tick(370)
        self.assertTrue(all(not r["history"] for r in self.tick(371, state)["robots"]))
        state = self.tick(372, self.tick(371, state))
        self.assertTrue(all(r["history"][0]["as_of"] == self.day(372) for r in state["robots"]))
        self.assertEqual(state, self.tick(372, state))
        prev = deepcopy(state)
        later = self.tick(373, state)
        self.assertEqual(state, prev)
        self.assertTrue(all(a["history"] == b["history"][:-1] and a["id"] == b["id"]
                            for a, b in zip(prev["robots"], later["robots"])))

    def test_missed_day_is_marked_never_backfilled(self):
        state = self.tick(370)
        state = self.tick(376, state)
        r = state["robots"][0]
        self.assertEqual(r["missed_observations"], [self.day(i) for i in range(372, 376)])
        self.assertEqual([x["as_of"] for x in r["history"]], [self.day(376)])
        self.assertEqual(r["history"][0]["observations"], 1)
        self.assertEqual(r["history"][0]["modeled_days"], 5)
        self.assertEqual(r["streak"], 0)

    def test_missing_and_revised_data_fail_closed_without_mutation(self):
        state = self.tick(370)
        prev = deepcopy(state)
        self.bars["BTC"][0][2] += 1
        with self.assertRaisesRegex(ValueError, "changed"):
            self.tick(371, state)
        self.assertEqual(state, prev)
        with self.assertRaisesRegex(ValueError, "unclosed"):
            self.tick(371, state, clock=371)
        del self.bars["BTC"][12]
        with self.assertRaises(ValueError):
            self.tick(371, state)

    def test_changed_engine_version_refuses_replay(self):
        state = self.tick(370)
        with patch("seiko_v3.lifecycle.ENGINE_POLICY_VERSION", 9001):
            with self.assertRaisesRegex(ValueError, "policy changed"):
                self.tick(372, state)
        self.assertTrue(all(not r["history"] for r in state["robots"]))

    def test_atomic_save_rejects_rewrites(self):
        state = self.tick(373, self.tick(372, self.tick(370)))
        f = self.root / "state" / "v3.json"
        save_state(f, state)
        self.assertEqual(load_state(f), state)
        edited = deepcopy(state)
        edited["robots"][0]["history"][0]["net_pct"] += .001
        with self.assertRaisesRegex(ValueError, "cannot be rewritten"):
            save_state(f, edited)
        self.assertEqual(load_state(f), state)
        self.assertNotIn("bars_prefix_sha256", public_report(state))

    def test_paper_gate_requires_14_distinct_timely_days(self):
        def fake_forward(spec, data, start, end, attempts):
            n = data.index[end] - data.index[start] + 1
            base = {"days": n, "net_pct": 3, "end_equity": 1030,
                    "max_drawdown_pct": 1, "closed_trades": 14 if n >= 120 else 1}
            return {"qualified": n >= 120, "results": {
                "strategy": base, "hold": {"net_pct": 1},
                "cash": {"net_pct": 0}, "stress": {"net_pct": 2}}}

        state = self.tick(370)
        for robot in state["robots"]:
            robot["historical"]["passed"] = True
        with patch("seiko_v3.lifecycle.validate_forward", side_effect=fake_forward):
            for i in range(371, 504):
                state = self.tick(i, state)
            self.assertTrue(all(r["status"] == "provisional" and r["streak"] == 13 for r in state["robots"]))
            self.assertEqual(state, self.tick(503, state))
            state = self.tick(504, state)
        self.assertTrue(all(r["status"] == "paper_validated" and r["streak"] == 14 for r in state["robots"]))

    def test_rejection_archives_without_erasing_lineage(self):
        def fake_forward(spec, data, start, end, attempts):
            n = data.index[end] - data.index[start] + 1
            return {"qualified": False, "results": {
                "strategy": {"days": n, "net_pct": -3, "end_equity": 970,
                             "max_drawdown_pct": 3, "closed_trades": 14 if n >= 120 else 1},
                "hold": {"net_pct": 1}, "cash": {"net_pct": 0}, "stress": {"net_pct": -4}}}

        state = self.tick(370)
        ids = [r["id"] for r in state["robots"]]
        with patch("seiko_v3.lifecycle.validate_forward", side_effect=fake_forward):
            for i in range(371, 492):
                state = self.tick(i, state)
        self.assertEqual(ids, [r["id"] for r in state["robots"][:10]])
        self.assertTrue(all(r["status"] == "archived" and len(r["history"]) == 120
                            for r in state["robots"][:10]))
        self.assertEqual(state["generations"][1]["id"], 2)
        self.assertEqual(len(set(ids) & set(state["generations"][1]["robot_ids"])), 0)

    def test_research_waits_in_queue_without_replacing_active_robots(self):
        state = self.tick(370)
        p = {"id": "safe-wait", "source": "gemini_structured",
             "spec": {"family": "trend", "assets": ["BTC"], "lookback": 47}}
        later = self.tick(370, state, {"hypotheses": [p, p]})
        self.assertEqual(len(later["research_queue"]), 1)
        self.assertEqual(state["robots"], later["robots"])
        self.assertEqual(public_report(later)["research_queue_counts"]["pending"], 1)
        self.assertEqual(later, self.tick(370, later, {"hypotheses": [p]}))

    def test_typed_research_hypotheses_are_optional_and_consumed_once(self):
        p = {"id": "safe-test", "spec": {"family": "trend", "assets": ["BTC"], "lookback": 47}}
        bad = {"id": "arbitrary-code", "spec": {"family": "trend", "assets": ["BTC"], "script": "no"}}
        state = self.tick(370, research={"hypotheses": [bad, p, p]})
        self.assertEqual(state["consumed_hypotheses"], ["safe-test"])
        self.assertEqual(sum(r["hypothesis_id"] == "safe-test" for r in state["robots"]), 1)


if __name__ == "__main__":
    unittest.main()
