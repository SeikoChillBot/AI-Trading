import unittest
from decimal import Decimal as D
from research_tools.euronext_cost_floor import roundtrip_cost_floor

class FloorTests(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(roundtrip_cost_floor(20).gross_return_fraction, 0)
    def test_fixed_inclusive_entry(self):
        for c in (20,50,100):
            v=roundtrip_cost_floor(c,buy_fixed=1,sell_fixed=1)
            self.assertEqual(v.entry_notional_eur,D(c-1))
            self.assertAlmostEqual(v.gross_return_fraction,D(2)/D(c-1),places=25)
    def test_double_fixed(self):
        for c in (20,50,100):
            v=roundtrip_cost_floor(c,buy_fixed=1,sell_fixed=1,stress=2)
            self.assertAlmostEqual(v.gross_return_fraction,D(4)/D(c-2),places=25)
    def test_partial_allocation(self):
        v=roundtrip_cost_floor(20,allocation='.25',buy_fixed=1,sell_fixed=1)
        self.assertEqual(v.allocated_eur,D(5))
        self.assertEqual(v.gross_return_fraction,D('.5'))
    def test_proportional_and_spread(self):
        v=roundtrip_cost_floor(50,buy_rate='.001',sell_rate='.001',ask_markup='.002',bid_markdown='.003')
        expected=D('1.001')*D('1.002')/(D('.999')*D('.997'))-1
        self.assertAlmostEqual(v.gross_return_fraction,expected,places=25)
    def test_full_cash_equation(self):
        v=roundtrip_cost_floor(100,allocation='.35',buy_fixed='.4',sell_fixed='.7',buy_rate='.002',sell_rate='.003',ask_markup='.001',bid_markdown='.002')
        units=(v.allocated_eur-D('.4'))/(D('1.002')*D('1.001'))
        exit=units*(1+v.gross_return_fraction)*D('.998')*D('.997')-D('.7')
        self.assertAlmostEqual(exit,v.allocated_eur,places=23)
    def test_blocked(self):
        self.assertEqual(roundtrip_cost_floor(1,buy_fixed=1).status,'blocked_entry_fixed_fee')
        self.assertEqual(roundtrip_cost_floor(1.5,buy_fixed=1).status,'blocked_entry_minimum')
    def test_invalid(self):
        for kw in ({'capital':'NaN'},{'capital':0},{'capital':20,'allocation':2},{'capital':20,'buy_fixed':-1},{'capital':20,'sell_rate':'.5','stress':2},{'capital':True}):
            with self.assertRaises(ValueError):roundtrip_cost_floor(**kw)
    def test_fixed_fee_notional_lowerbound(self):
        for c in (20,50,100):
            fixed=roundtrip_cost_floor(c,buy_fixed=1,sell_fixed=1)
            costly=roundtrip_cost_floor(c,buy_fixed=1,sell_fixed=1,ask_markup='.001',bid_markdown='.001')
            self.assertGreater(costly.gross_return_fraction,fixed.gross_return_fraction)
