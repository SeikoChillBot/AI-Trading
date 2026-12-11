"""Financial arithmetic, point-in-time semantics and paper validation controls."""
import copy
from datetime import date, timedelta
import json
import math
import unittest
from unittest.mock import patch

from seiko_v3 import engine


def bars(count=440, step=0.01):
    day = date(2024, 1, 1)
    return {
        asset: [
            [(day + timedelta(days=i)).isoformat(),
             100 * scale * (1 + step) ** i,
             100 * scale * (1 + step) ** i]
            for i in range(count)
        ]
        for asset, scale in (("BTC", 1), ("ETH", 2), ("SOL", 3))
    }


MOMENTUM = {
    "family": "momentum", "assets": ["BTC"],
    "lookback": 3, "threshold": 0.01, "rebalance_days": 1,
}


class EngineTest(unittest.TestCase):
    def test_strict_data_schema_dates_prices_gaps_duplicate_and_misaligned(self):
        for alter in (
            lambda v: v["BTC"][1].__setitem__(1, True),
            lambda v: v["ETH"][3].__setitem__(2, math.nan),
            lambda v: v["ETH"][3].__setitem__(2, 0),
            lambda v: v["SOL"][1].__setitem__(0, "2024-01-01"),
            lambda v: v["SOL"][1].__setitem__(0, "20240102"),
            lambda v: v["SOL"].pop(1),
            lambda v: v["SOL"].pop(),
        ):
            with self.subTest(alter=alter):
                market = bars(10)
                alter(market)
                with self.assertRaises(ValueError):
                    engine.MarketData(market)

    def test_validation_rejects_malformed_unbounded_or_arbitrary_parameters(self):
        for patch in (
            {"lookback": True}, {"lookback": 181}, {"threshold": math.inf},
            {"rebalance_days": 0}, {"assets": ["DOGE"]}, {"assets": ["BTC", "BTC"]},
            {"family": "from_shell"}, {"python": "return 42"}, {"max_allocation": 0.75},
            {"confirmations": ["exec"]}, {"family": "dual_confirmation"},
            {"confirmations": ["ema_uptrend", "ema_uptrend"]},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                engine.validate_spec(dict(MOMENTUM, **patch))

    def test_start_and_end_are_inclusive_and_unobserved_times_fail(self):
        market = engine.MarketData(bars(), as_of="2024-02-01")
        result = engine.evaluate(MOMENTUM, market, "2024-01-30", "2024-02-01")
        self.assertEqual(result["days"], 3)
        self.assertEqual([item[0] for item in result["curve"]],
                         ["2024-01-30", "2024-01-31", "2024-02-01"])
        with self.assertRaises(ValueError):
            engine.evaluate(MOMENTUM, market, end="2024-02-02")

    def test_hold_spends_exact_capital_and_marks_exit_fee_once(self):
        market = bars(2, 0)
        market["BTC"][-1][2] = 120
        result = engine.evaluate({"family": "hold", "assets": ["BTC"]}, market, fee=0.01)
        units = 1000 / (100 * 1.01)
        self.assertAlmostEqual(result["end_equity"], units * 120 * 0.99)
        self.assertAlmostEqual(result["fees_paid"], units * 100 * .01)
        self.assertEqual(result["cash"], 0)
        self.assertEqual(result["filled_orders"], 1)
        self.assertEqual(result["closed_trades"], 0)

    def test_signal_is_prior_close_even_if_current_day_close_collapses(self):
        market = bars(27)
        day = market["BTC"][25][0]
        unchanged = engine.evaluate(MOMENTUM, market, day, day, fee=0.01)
        market["BTC"][25][2] = 1
        collapse = engine.evaluate(MOMENTUM, market, day, day, fee=0.01)
        for key in ("filled_orders", "fees_paid", "turnover_pct", "cash"):
            self.assertEqual(unchanged[key], collapse[key])
        self.assertEqual(collapse["filled_orders"], 1)
        self.assertTrue(collapse["stopped"])
        self.assertLess(collapse["end_equity"], unchanged["end_equity"])

    def test_gap_stop_fills_next_open_with_no_idealized_limit(self):
        market = bars(28)
        start, opening, _ = market["BTC"][25]
        second = market["BTC"][26][0]
        market["BTC"][26][1:] = [opening / 2, opening / 2]
        market["BTC"][27][1:] = [opening / 2, opening / 2]
        result = engine.evaluate(MOMENTUM, market, start, fee=0.01)
        allocated = 500
        sell_notional = (allocated / 1.01) * 0.5
        self.assertAlmostEqual(result["end_equity"], 500 + sell_notional * 0.99)
        self.assertAlmostEqual(result["fees_paid"], (allocated / 1.01 + sell_notional) * .01)
        self.assertGreater(result["max_drawdown_pct"], 25)
        self.assertEqual(result["closed_trades"], 1)
        self.assertEqual(result["filled_orders"], 2)
        self.assertTrue(result["stopped"])
        self.assertEqual(result["curve"][1][0], second)
        self.assertAlmostEqual(result["curve"][1][1], result["end_equity"])

    def test_open_gap_risk_stop_may_overshoot_before_seeing_same_day_recovery(self):
        market = bars(30)
        day, open_price, _ = market["BTC"][25]
        market["BTC"][26][1:] = [open_price / 2, open_price * 5]
        result = engine.evaluate(MOMENTUM, market, day, fee=0)
        self.assertTrue(result["stopped"])
        self.assertAlmostEqual(result["end_equity"], 750)
        self.assertEqual(result["filled_orders"], 2)

    def test_double_cost_cash_hold_and_same_dates(self):
        market = engine.MarketData(bars(60, 0.004))
        result = engine.compare(MOMENTUM, market, market.dates[25], fee=0.01)
        self.assertEqual(result["stress"]["fee"], 0.02)
        self.assertEqual(result["cash"]["net_pct"], 0)
        self.assertEqual(result["cash"]["filled_orders"], 0)
        for key in ("hold", "cash", "stress"):
            self.assertEqual(result[key]["days"], result["strategy"]["days"])
            self.assertEqual(result[key]["initial_equity"], result["strategy"]["initial_equity"])
        self.assertGreater(result["strategy"]["net_pct"], result["stress"]["net_pct"])
        self.assertAlmostEqual(result["excess_vs_hold_pct_points"],
                               result["strategy"]["net_pct"] - result["hold"]["net_pct"])
        json.dumps(result, allow_nan=False)

    def test_risk_allocation_is_asymmetric_by_preceding_regime(self):
        market = bars(50, step=0.002)
        for i, multiplier in enumerate((1.10, 1.01, .85, 1.04, 1.20), start=25):
            market["BTC"][i][1:] = [market["BTC"][i][1] * multiplier] * 2
        data = engine.MarketData(market)
        labels = data.regimes(("BTC",))
        self.assertEqual(labels[25], "range")
        self.assertEqual(labels[30], "high_volatility")
        # Range regime reduces the position sizing to 75% of the .50 cap.
        spec = dict(MOMENTUM, threshold=0)
        first = engine.evaluate(spec, data, data.dates[25], data.dates[25], fee=0)
        volatile = engine.evaluate(spec, data, data.dates[30], data.dates[30], fee=0)
        self.assertAlmostEqual(first["cash"], 625)
        self.assertAlmostEqual(volatile["cash"], 900)

    def test_expiry_counts_only_real_roundtrips_and_friction_attribution(self):
        data = engine.MarketData(bars(30))
        m = engine.evaluate(dict(MOMENTUM, max_hold_days=2), data,
                            data.dates[25], data.dates[27], fee=0.01)
        self.assertEqual(m["filled_orders"], 2)
        self.assertEqual(m["closed_trades"], 1)
        self.assertAlmostEqual(sum(r["pnl_usd"] for r in m["regimes"].values()),
                               m["end_equity"] - m["initial_equity"])
        self.assertAlmostEqual(sum(r["fees_paid"] for r in m["regimes"].values()),
                               m["fees_paid"])
        self.assertFalse(m["real_orders"])

    def test_warmup_and_inactive_are_not_false_successes(self):
        m = engine.compare(MOMENTUM, bars(40, step=-0.005))
        self.assertIn("no_fills", m["diagnostics"]["observations"])
        self.assertIn("beats_hold_but_not_cash", m["diagnostics"]["observations"])
        self.assertIsNone(m["strategy"]["sharpe"])
        self.assertEqual(m["strategy"]["net_pct"], 0)

    def test_history_blocks_reserved_holdout_and_no_later_bar_leakage(self):
        market = bars()
        end = market["BTC"][420][0]
        result = engine.validate_history(MOMENTUM, market, end=end)
        self.assertEqual(len(result["folds"]), 4)
        self.assertEqual(result["holdout"]["strategy"]["days"], 90)
        self.assertEqual(result["holdout"]["strategy"]["end"], end)
        all_blocks = [r["strategy"] for r in result["folds"]] + [result["holdout"]["strategy"]]
        for a, b in zip(all_blocks, all_blocks[1:]):
            self.assertEqual(date.fromisoformat(b["start"]) - date.fromisoformat(a["end"]),
                             timedelta(days=1))
        market["BTC"][421][2] *= 30
        self.assertEqual(result, engine.validate_history(MOMENTUM, market, end=end))
        self.assertTrue(result["historical_only"])

    def test_history_does_not_pass_for_insufficient_sample(self):
        m = engine.validate_history(MOMENTUM, bars(120))
        self.assertFalse(m["passed"])
        self.assertIsNone(m["holdout"])

    def test_forward_does_not_qualify_119_days_or_inactive_cash(self):
        data = engine.MarketData(bars(170))
        short = engine.validate_forward(MOMENTUM, data, data.dates[25], data.dates[143])
        self.assertFalse(short["qualified"])
        self.assertFalse(short["checks"]["minimum_days"])
        self.assertEqual(short["status"], "observing")
        cash = engine.validate_forward({"family": "cash", "assets": ["BTC"]}, data, data.dates[25])
        self.assertFalse(cash["qualified"])
        self.assertTrue(cash["checks"]["minimum_days"])
        self.assertFalse(cash["checks"]["minimum_closed_trades"])
        self.assertFalse(cash["checks"]["minimum_net_gain"])
        self.assertFalse(cash["checks"]["confidence"])
        self.assertEqual(cash["status"], "not_qualified")

    def test_prospective_qualification_requires_all_gates_and_evidence(self):
        # Isolate the gate; this fixture is not a strategy performance claim.
        data = engine.MarketData(bars(145))
        first = data.dates[25]
        n = len(data.dates[25:])
        self.assertEqual(n, 120)
        def curve(rate):
            return [[day, 1000 * (1 + rate) ** i]
                    for i, day in enumerate(data.dates[25:], 1)]
        eligible = {"days": n, "closed_trades": 12, "net_pct": 2.0,
                    "max_drawdown_pct": 9.0, "stopped": False, "sharpe": 1.5,
                    "profit_factor": 2.0, "losing_trades": 4, "winning_trades": 8,
                    "initial_equity": 1000, "curve": curve(.000165)}
        case = {"strategy": eligible, "stress": dict(eligible, net_pct=1.0),
                "hold": {"initial_equity": 1000, "curve": curve(.00007)},
                "excess_vs_hold_pct_points": 1.0, "excess_vs_cash_pct_points": 2.0}
        with patch("seiko_v3.engine.compare", return_value=case):
            forward = engine.validate_forward(MOMENTUM, data, first, attempts=10)
        self.assertTrue(forward["qualified"])
        self.assertTrue(all(forward["checks"].values()))
        self.assertGreater(forward["confidence_lower_bounds"]["excess_vs_hold"], 0)
        for override in ({"closed_trades": 11}, {"net_pct": 1.999999},
                         {"stopped": True}, {"max_drawdown_pct": 10.1}):
            candidate = dict(case, strategy=dict(eligible, **override))
            with self.subTest(override=override), patch(
                "seiko_v3.engine.compare", return_value=candidate
            ):
                self.assertFalse(engine.validate_forward(MOMENTUM, data, first)["qualified"])

    def test_bootstrap_limit_attempts_never_improves_confidence(self):
        values = [0.002 if i % 2 else -0.001 for i in range(120)]
        self.assertGreater(engine._lower_bound(values, 1), 0)
        self.assertLessEqual(engine._lower_bound(values, 10), engine._lower_bound(values, 1))
        self.assertIsNone(engine._lower_bound(values, 1000))

    def test_redundancy_is_deterministic_and_requires_common_dates(self):
        data = engine.MarketData(bars(90))
        first = engine.evaluate(MOMENTUM, data, data.dates[25])
        self.assertTrue(engine.redundancy(first, copy.deepcopy(first))["redundant"])
        short = engine.evaluate(MOMENTUM, data, data.dates[80])
        self.assertFalse(engine.redundancy(first, short)["redundant"])
        cash = engine.evaluate({"family": "cash", "assets": ["BTC"]}, data, data.dates[25])
        self.assertFalse(engine.redundancy(first, cash)["redundant"])
        self.assertIsNone(engine.redundancy(first, cash)["correlation"])

    def test_ensemble_is_canonical_and_requires_both_signals(self):
        sparse = engine.MarketData(bars(100, 0.015))
        good = dict(MOMENTUM, family="trend")
        bad = dict(MOMENTUM, family="rsi_reversal")
        spec = dict(MOMENTUM, family="ensemble", components=[good, bad])
        canonical = engine.validate_spec(spec)
        self.assertEqual(canonical, engine.validate_spec(dict(spec, components=[bad, good])))
        self.assertEqual(engine.evaluate(spec, sparse)["filled_orders"], 0)

    def test_gemini_confirmations_are_enforced_not_ignored(self):
        data = engine.MarketData(bars(90, 0.01))
        conf = dict(MOMENTUM, confirmations=["rsi_oversold"])
        self.assertGreater(engine.evaluate(MOMENTUM, data)["filled_orders"], 0)
        self.assertEqual(engine.evaluate(conf, data)["filled_orders"], 0)
        dual = dict(MOMENTUM, family="dual_confirmation",
                    confirmations=["positive_momentum", "ema_uptrend"])
        self.assertGreater(engine.evaluate(dual, data)["filled_orders"], 0)


if __name__ == "__main__":
    unittest.main()
