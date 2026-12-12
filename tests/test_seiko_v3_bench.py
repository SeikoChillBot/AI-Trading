"""Integration regressions for the training-only research sidecar."""
import copy
import json
from datetime import date, timedelta
from pathlib import Path
import unittest

from seiko_v3.lifecycle import _require_append, cycle, public_report

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "state/seiko_v3"


class ResearchBenchTest(unittest.TestCase):
    def test_full_roster_gets_a_diagnostic_with_no_new_robot_or_holdout_overlap(self):
        bars = json.loads((DATA / "bars.json").read_text())
        previous = json.loads((DATA / "roster.json").read_text())
        cutoff = previous["as_of"]
        bars = {asset: [row for row in rows if row[0] <= cutoff] for asset, rows in bars.items()}
        wall = (date.fromisoformat(cutoff) + timedelta(days=1)).isoformat()
        idea = {"id": "test-independent-bench", "source": "gemini_structured",
                "spec": {"family": "mean_reversion", "assets": ["SOL"], "lookback": 60}}
        state = cycle(ROOT, bars, previous, {"hypotheses": [idea]}, launched_on=wall)
        self.assertEqual(state["robots"], previous["robots"])
        self.assertEqual(state["generations"], previous["generations"])
        self.assertEqual(state["consumed_hypotheses"], previous["consumed_hypotheses"])
        hit = next(r for r in state["research_bench"] if r["hypothesis_id"] == idea["id"])
        self.assertEqual(hit["classification"], "training_diagnostic_only")
        self.assertGreaterEqual(hit["days"], 30)
        for robot in state["robots"]:
            holdout = robot["historical"].get("holdout") or {}
            start = (holdout.get("strategy") or {}).get("start")
            if start:
                self.assertLess(hit["last_day"], start)
        for key in ("net_pct", "double_fee_net_pct", "hold_net_pct", "cash_net_pct"):
            self.assertIsInstance(hit[key], (float, int))
        before = copy.deepcopy(state)
        projected = public_report(state)["research_bench"]
        self.assertEqual([{k: v for k, v in r.items() if k != "profile"} for r in projected],
                         state["research_bench"])
        projected_hit = next(r for r in projected if r["hypothesis_id"] == idea["id"])
        self.assertEqual(projected_hit["profile"]["lookback"], 60)
        projected_hit["profile"]["lookback"] = 20
        self.assertEqual(state, before)
        self.assertEqual(cycle(ROOT, bars, state, {"hypotheses": [idea]}, launched_on=wall), state)
        changed = copy.deepcopy(state)
        changed["research_bench"][-1]["net_pct"] += .25
        with self.assertRaisesRegex(ValueError, "cannot be rewritten"):
            _require_append(state, changed)
