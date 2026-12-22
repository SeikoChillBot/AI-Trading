import unittest
from decimal import Decimal as D
from seiko_v3.capital import Lots
from seiko_v3.research_risk_guard import preview_buy, SHOCK


class ResearchStressGuardTests(unittest.TestCase):
    def preview(self, **kw):
        base = dict(cash=20, peak=20, holdings=[], asset="BTC", price=100000,
                    max_budget=10, fee=".009")
        base.update(kw)
        return preview_buy(**base)

    def test_synthetic_matrix_never_exceeds_budget_or_floor(self):
        for capital in (20, 50, 100):
            for fee in (D(".009"), D(".018")):
                for asset, price in (("BTC", 100000), ("ETH", 3000), ("SOL", 100)):
                    with self.subTest(capital=capital, fee=fee, asset=asset):
                        p = self.preview(cash=capital, peak=capital, asset=asset,
                                         price=price, max_budget=D(capital)/2, fee=fee)
                        self.assertTrue(p.allowed, p)
                        self.assertLessEqual(p.paid, D(capital)/2)
                        self.assertLessEqual(p.paid, p.budget)
                        gross, charge = Lots().sell(asset, p.units, D(price)*(1-SHOCK), fee)
                        self.assertEqual(p.stress_equity, D(capital)-p.paid+D(str(gross))-D(str(charge)))
                        self.assertGreaterEqual(p.stress_equity, p.floor)
                        self.assertLess(p.budget, D(capital)/2)

    def test_second_proposal_needs_updated_holdings(self):
        for capital in (20,50,100):
            for fee in (D(".009"), D(".018")):
                first=self.preview(cash=capital,peak=capital,max_budget=D(capital)/3,fee=fee)
                self.assertTrue(first.allowed, first)
                second=self.preview(cash=D(capital)-first.paid,peak=capital,
                                    holdings=[("BTC",first.units,100000)],
                                    asset="ETH",price=3000,max_budget=D(capital)/3,fee=fee)
                self.assertFalse(second.allowed, second)
                self.assertEqual(second.units,0)

    def test_previous_loss_reduces_affordable_size(self):
        p=self.preview(cash=19, peak=20)
        self.assertFalse(p.allowed)
        self.assertEqual(p.reason,"entry_below_minimum")

    def test_existing_unliquidatable_lot_vetoes_addition(self):
        p=self.preview(holdings=[("SOL",D(".05"),10)])
        self.assertEqual(p.reason,"existing_lot_not_liquidatable")

    def test_no_headroom_at_floor(self):
        p=self.preview(cash=18, peak=20)
        self.assertEqual(p.reason,"no_risk_headroom")

    def test_proposed_lot_cannot_be_sold_at_stress_minimum(self):
        p=self.preview(cash=20,peak=20,asset="SOL",price=10,max_budget=D(".58"))
        self.assertEqual(p.reason,"proposed_lot_not_liquidatable")

    def test_minimum_order_not_raised(self):
        p=self.preview(max_budget=5)
        self.assertFalse(p.allowed)
        self.assertEqual(p.paid,0)

    def test_zero_and_invalid_inputs_fail_closed(self):
        self.assertFalse(self.preview(max_budget=0).allowed)
        for kw in (dict(cash=float("nan")),dict(peak=0),dict(price=0),
                   dict(asset="X"),dict(fee=-1),dict(cash=True),
                   dict(holdings=[("BTC",D(".001"),100000)])):
            with self.subTest(kw=kw):
                with self.assertRaises(ValueError): self.preview(**kw)

    def test_peak_updated_from_current_mark(self):
        p=self.preview(cash=21,peak=20)
        self.assertEqual(p.floor,D("18.90"))


if __name__ == "__main__":
    unittest.main()
