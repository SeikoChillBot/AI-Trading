from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from dataclasses import replace, FrozenInstanceError
import unittest

from research_tools.spot_ledger_pilot import Policy, start, advance, STEP
from research_tools.spot_quote_pilot import Timing, Unavailable

CLOSE = datetime(2026,1,1,1,tzinfo=timezone.utc)
ID = "a"*64


def policy():
    return Policy("XBTUSD", CLOSE, CLOSE-STEP-timedelta(seconds=1), ID)


def frame(n=0, signal="enter", bid="1000", ask="1000.1", size="1", **changes):
    close = CLOSE+n*STEP
    t = close+timedelta(seconds=2)
    timing = Timing(close, t, t, t+timedelta(seconds=1),
                    t+timedelta(seconds=2), t+timedelta(seconds=2),
                    t-timedelta(seconds=2), t-timedelta(seconds=1),
                    int(t.timestamp()-1))
    pair = {"error": [], "result": {"XXBTZUSD": {
        "altname":"XBTUSD","status":"online","ordermin":"0.00006",
        "costmin":"0.5","tick_size":"0.1","lot_decimals":8,"cost_decimals":5}}}
    status = {"error": [], "result": {"status":"online"}}
    book = {"error": [], "result":{"XXBTZUSD":{
        "asks":[[ask,size,int(t.timestamp())]],
        "bids":[[bid,size,int(t.timestamp())]]}}}
    kw = dict(signal_id=ID, signal=signal, pair_response=pair,
              status_response=status, book_response=book, timing=timing)
    kw.update(changes)
    return kw


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.l = start(policy())

    def test_registered_before_interval(self):
        with self.assertRaises(Unavailable):
            replace(policy(), registered_at=CLOSE-STEP)

    def test_identity_frozen(self):
        with self.assertRaises(FrozenInstanceError):
            self.l.policy.pair = "ETHUSD"
        self.assertNotEqual(policy().identity, replace(policy(),signal_id="b"*64).identity)

    def test_all_independent(self):
        l = advance(self.l, **frame())
        self.assertEqual(len(l.accounts),18)
        self.assertEqual(self.l.observations,0)
        self.assertEqual(len({(a.start,a.stress,a.kind) for a in l.accounts}),18)
        for a in l.accounts:
            self.assertGreaterEqual(a.cash,0)
            self.assertGreaterEqual(a.units,0)
            if a.kind=="cash":
                self.assertEqual(a.equity,a.start)
            else:
                self.assertEqual(a.orders,1)
                self.assertGreater(a.units,0)
                self.assertLess(a.equity,a.start)
                if a.kind=="strategy":
                    self.assertLessEqual(a.start-a.cash,a.start*D(".30"))

    def test_duplicates_and_old_ignored(self):
        l=advance(self.l,**frame())
        self.assertIs(advance(l,**frame(signal="exit")),l)
        self.assertIs(advance(l,**frame(-1)),l)

    def test_gap_halts_no_retrofill(self):
        l=advance(self.l,**frame())
        gap=advance(l,**frame(2))
        self.assertTrue(gap.halted)
        self.assertEqual(gap.accounts,l.accounts)
        self.assertIs(advance(gap,**frame(1)),gap)

    def test_first_gap(self):
        self.assertTrue(advance(self.l,**frame(1)).halted)

    def test_signal_mismatch(self):
        self.assertTrue(advance(self.l,**frame(signal_id="b"*64)).halted)

    def test_stale_data(self):
        f=frame()
        f["timing"]=replace(f["timing"],age_seconds=2)
        l=advance(self.l,**f)
        self.assertTrue(l.halted)
        self.assertEqual(l.observations,0)

    def test_roundtrip_no_short(self):
        l=advance(self.l,**frame())
        l=advance(l,**frame(1,signal="exit"))
        again=advance(l,**frame(2,signal="exit"))
        for a,b in zip(l.accounts,again.accounts):
            self.assertEqual(a.orders,b.orders)
            if a.kind=="strategy":
                self.assertEqual(a.closures,1)
                self.assertEqual(a.units,0)
                self.assertLess(a.cash,a.start)

    def test_stop_locked_after_shock(self):
        l=advance(self.l,**frame())
        l=advance(l,**frame(1,bid="500",ask="500.1"))
        r=advance(l,**frame(2,bid="1000",ask="1000.1"))
        for a,b in zip(l.accounts,r.accounts):
            if a.kind=="strategy":
                self.assertTrue(a.locked)
                self.assertEqual(a.closures,1)
                self.assertEqual(a.orders,b.orders)
                self.assertGreater(a.worst_dd,D(".10"))

    def test_hold_missing_initial_not_reconstructed(self):
        l=advance(self.l,**frame(size="0.00006"))
        r=advance(l,**frame(1))
        for a,b in zip(l.accounts,r.accounts):
            if a.kind=="hold":
                self.assertFalse(a.comparable)
                self.assertEqual(a,b)

    def test_below_minimum_no_increase(self):
        l=advance(self.l,**frame(bid="200000",ask="200000.1"))
        a=next(x for x in l.accounts if x.kind=="strategy" and x.start==20)
        self.assertEqual(a.cash,20)
        self.assertEqual(a.orders,0)
        self.assertIn("below_minimum",a.status)

    def test_stress_can_refuse_entry(self):
        l=advance(self.l,**frame(bid="900",ask="1000"))
        self.assertTrue(any("shock_floor" in a.status for a in l.accounts if a.kind=="strategy"))

    def test_safety_not_an_order(self):
        l=advance(self.l,**frame())
        self.assertTrue(l.paper_only)
        self.assertFalse(l.real_orders)

if __name__=="__main__":
    unittest.main()
