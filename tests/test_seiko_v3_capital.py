"""Execution frictions and independent forward calendar; no external I/O."""
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal
import unittest

from seiko_v3 import capital as c, engine


MOMENTUM = {"family": "momentum", "assets": ["BTC"], "lookback": 3}


def bars_until(end):
    first = date(2026, 4, 1)
    return {"BTC": [[(first + i * c.DAY).isoformat(), 45000 + i, 45000 + i]
                    for i in range((end - first).days + 1)]}


def status():
    return {"robots": [{"id": "test", "status": "observing", "spec": MOMENTUM,
                        "engine_policy_version": 1,
                        "historical": {"holdout": {"strategy": {"start": "2026-09-12"}}}}]}


class LotsTest(unittest.TestCase):
    def test_exact_quantity_and_notional_minima(self):
        lots = c.Lots()
        for asset, price, budget in [("BTC", 50000, 3), ("ETH", 1500, 3), ("SOL", 60, 3)]:
            with self.subTest(asset=asset):
                self.assertIsNone(lots.buy(asset, budget - 1e-6, price, 0))
                units, gross, total = lots.buy(asset, budget, price, 0)
                self.assertEqual(Decimal(str(units)), c.MIN_UNITS[asset])
                self.assertEqual(gross, total)
                self.assertEqual(lots.sell(asset, units, price, 0), (gross, 0))
        self.assertIsNone(lots.buy("SOL", .49999, 5, 0))
        self.assertEqual(lots.buy("SOL", .50, 5, 0), (.1, .50, .50))
        self.assertIsNone(lots.sell("SOL", .1, 4.99, .009))

    def test_rounding_cannot_exceed_budget_even_with_double_cost(self):
        for capital in c.CAPITALS:
            for rate in (.009, .018):
                units, gross, spent = c.Lots().buy("BTC", capital, 46932.7, rate)
                self.assertLessEqual(spent, capital)
                self.assertEqual(round(units, 8), units)
                self.assertAlmostEqual(gross, units * 46932.7)
                self.assertGreaterEqual(spent - gross + 1e-12, gross * rate)

    def test_unavailable_hold_not_delayed_or_reported_as_cash(self):
        data = {"BTC": [["2026-01-01", 500000, 500000], ["2026-01-02", 50000, 50000]]}
        lots = c.Lots()
        result = engine.evaluate({"family": "hold", "assets": ["BTC"]}, data,
                                 initial=20, lot_model=lots)
        self.assertEqual((result["filled_orders"], lots.refused_buy), (0, 1))
        metrics = c.scenario(MOMENTUM, data, None, None, 20)
        self.assertIsNone(metrics["hold"])
        self.assertEqual(metrics["cash"], 0)

    def test_stop_does_not_invent_sale_below_minimum(self):
        data = {"BTC": [[(date(2026, 1, 1) + i * c.DAY).isoformat(), 45000 + i * 100,
                        45000 + i * 100] for i in range(32)]}
        data["BTC"][-2][2] = 100
        data["BTC"][-1][1:] = [100, 100]
        lots = c.Lots()
        result = engine.evaluate(dict(MOMENTUM, threshold=0), data, data["BTC"][-2][0],
                                 initial=20, lot_model=lots)
        self.assertTrue(result["stopped"] and lots.locked)
        self.assertEqual((result["closed_trades"], lots.refused_sell), (0, 1))
        self.assertEqual(result["filled_orders"], 1)

    def test_default_compare_is_unchanged(self):
        # Digest of complete strategy, stress, Hold, Cash and curves before lot support.
        data = {"BTC": [[(date(2024, 1, 1) + timedelta(days=i)).isoformat(), 100+i, 100+i]
                        for i in range(80)]}
        before = engine.compare(MOMENTUM, data)
        self.assertEqual(c.digest(before),
                         "73fd3b0d1cc875563bba352135feb958d705237b7a9d0f99ee4ad3d2c4fb0ea2")
        c.scenario(MOMENTUM, data, None, None, 20)
        self.assertEqual(before, engine.compare(MOMENTUM, data))


class ObservationsTest(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 12)
        self.bars = bars_until(self.today - c.DAY)
        self.seed = c.seed(status(), engine.MarketData(self.bars))
        self.ledger = c.advance(self.seed, self.bars, self.today)

    def test_seed_uses_train_only_and_never_qualifies(self):
        changed = deepcopy(self.bars)
        changed["BTC"][-1][-1] = 100
        self.assertEqual(self.seed, c.seed(status(), engine.MarketData(changed)))
        self.assertFalse(self.seed["selection"] or self.seed["real_orders"])
        self.assertIsNone(self.seed["robots"][0]["latest"])
        invalid = status()
        invalid["robots"][0]["historical"]["holdout"]["strategy"]["start"] = c.TRAIN[1]
        with self.assertRaises(ValueError):
            c.seed(invalid, engine.MarketData(self.bars))

    def test_first_partial_week_excluded_then_monday_to_sunday(self):
        ledger = self.ledger
        self.assertEqual(ledger["start"], "2026-12-13")
        for i in range(1, 10):
            today = self.today + i * c.DAY
            bars = bars_until(today - c.DAY)
            ledger = c.advance(ledger, bars, today)
            self.assertEqual(ledger, c.advance(ledger, bars, today))
            self.assertEqual(len(ledger["observations"]), i - 1)
            if i < 9:
                self.assertFalse(ledger["robots"][0]["weeks"])
        week = ledger["robots"][0]["weeks"][0]
        self.assertEqual(week["end"], "2026-12-20")
        self.assertEqual(week["returns"]["20"]["net"], 0)
        self.assertEqual(week["returns"]["20"]["orders"], 0)
        self.assertGreater(week["returns"]["20"]["hold"], 0)
        self.assertFalse(self.ledger["observations"])

    def test_week_returns_and_unavailable_boundaries(self):
        old = dict(net=10, hold=20, stress=0, orders=3, locked=False)
        new = dict(net=21, hold=8, stress=-5, orders=5, locked=False)
        self.assertEqual(c.week(old, new),
                         dict(net=10, hold=-10, stress=-5, orders=2, cash=0))
        self.assertIsNone(c.week(dict(old, locked=True), new)["net"])
        self.assertIsNone(c.week(None, dict(new, hold=None))["hold"])

    def test_fail_closed_on_stale_future_missed_revised_and_mutated_spec(self):
        with self.assertRaises(ValueError):
            c.advance(self.ledger, self.bars, self.today + c.DAY)
        with self.assertRaises(ValueError):
            c.advance(self.ledger, bars_until(self.today), self.today)
        with self.assertRaises(ValueError):
            c.advance(self.ledger, bars_until(self.today + 2*c.DAY), self.today + 3*c.DAY)
        revised = deepcopy(self.bars)
        revised["BTC"][0][1] += 1
        with self.assertRaises(ValueError):
            c.advance(self.ledger, revised, self.today)
        mutated = deepcopy(self.ledger)
        mutated["robots"][0]["spec"]["threshold"] = 0
        with self.assertRaises(ValueError):
            c.advance(mutated, self.bars, self.today)


if __name__ == "__main__":
    unittest.main()
