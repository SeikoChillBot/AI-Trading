import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from research_tools.spot_quote_pilot import (Timing, Unavailable, inspect_quote,
    estimate_buy, estimate_sell, LOT, QUOTE, PAIRS)

def envelope(result):
    return {"error": [], "result": result}

def fixture(asset="XBTUSD", price="100000.0"):
    now = datetime(2026,1,1,0,2,0,tzinfo=timezone.utc)
    dt = lambda s: now+timedelta(seconds=s)
    timing = Timing(dt(-120),dt(-1),now,dt(1),dt(2),dt(2),
                    dt(-4),dt(-3),int(dt(-4).timestamp()))
    key, minimum, tick = PAIRS[asset]
    p = D(price); tickd=D(tick)
    meta = envelope({key: {"altname":asset,"status":"online","ordermin":minimum,
        "costmin":"0.5","tick_size":tick,"lot_decimals":8,"cost_decimals":5}})
    status = envelope({"status":"online"})
    ts = int(now.timestamp())
    book = envelope({key: {"asks":[[str(p),"1.00000000",ts],
        [str(p+tickd),"2.00000000",ts]],
        "bids":[[str(p-tickd),"1.00000000",ts],
        [str(p-2*tickd),"2.00000000",ts]]}})
    return asset, meta, status, book, timing

class QuotePilotTests(unittest.TestCase):
    def ok(self, asset="XBTUSD", price="100000.0"):
        return inspect_quote(*fixture(asset, price))
    def reject(self, args, reason):
        with self.assertRaisesRegex(Unavailable, reason):
            inspect_quote(*args)
    def test_allowed_all_assets_and_clock(self):
        for a,p in [("XBTUSD","100000.0"),("ETHUSD","3000.00"),("SOLUSD","100.00")]:
            s=self.ok(a,p)
            self.assertEqual(s.asset,a)
            self.assertGreater(s.ask,s.bid)
    def test_signal_not_after_close(self):
        *a,t=fixture();self.reject(a+[replace(t,signal_received=t.closed_at)],"invalid_observation_time")
    def test_stale_signal(self):
        *a,t=fixture();self.reject(a+[replace(t,closed_at=t.closed_at-timedelta(hours=1))],"invalid_observation_time")
    def test_retroactive_quote(self):
        *a,t=fixture();self.reject(a+[replace(t,requested=t.decided-timedelta(seconds=1))],"invalid_observation_time")
    def test_request_timeout(self):
        *a,t=fixture();self.reject(a+[replace(t,received=t.requested+timedelta(seconds=11),as_of=t.requested+timedelta(seconds=11))],"invalid_observation_time")
    def test_stale_quote(self):
        *a,t=fixture();self.reject(a+[replace(t,as_of=t.received+timedelta(seconds=6))],"invalid_observation_time")
    def test_clock_mismatch(self):
        *a,t=fixture();self.reject(a+[replace(t,server_unix=t.server_unix-100)],"clock_mismatch")
    def test_cached(self):
        *a,t=fixture();self.reject(a+[replace(t,age_seconds=1)],"cached_or_invalid_age")
    def test_naive_date(self):
        *a,t=fixture();self.reject(a+[replace(t,decided=t.decided.replace(tzinfo=None))],"utc_required")
    def test_market_unavailable(self):
        a,m,s,b,t=fixture();s["result"]["status"]="cancel_only";self.reject([a,m,s,b,t],"market_unavailable")
    def test_pair_minimum_changed(self):
        a,m,s,b,t=fixture();m["result"]["XXBTZUSD"]["ordermin"]="0.0001";self.reject([a,m,s,b,t],"metadata_changed")
    def test_api_error(self):
        a,m,s,b,t=fixture();b["error"]=["EGeneral"];self.reject([a,m,s,b,t],"response_error")
    def test_wrong_book(self):
        a,m,s,b,t=fixture();b["result"]["OTHER"]=b["result"].pop("XXBTZUSD");self.reject([a,m,s,b,t],"wrong_book")
    def test_crossed_book(self):
        a,m,s,b,t=fixture();b["result"]["XXBTZUSD"]["bids"][0][0]="100000.1";self.reject([a,m,s,b,t],"crossed_book")
    def test_future_timestamp(self):
        a,m,s,b,t=fixture();b["result"]["XXBTZUSD"]["asks"][0][2]+=100;self.reject([a,m,s,b,t],"invalid_price_size_or_time")
    def test_bad_tick(self):
        a,m,s,b,t=fixture();b["result"]["XXBTZUSD"]["asks"][0][0]="100000.01";self.reject([a,m,s,b,t],"invalid_price_size_or_time")
    def test_wrong_order(self):
        a,m,s,b,t=fixture();b["result"]["XXBTZUSD"]["asks"].reverse();self.reject([a,m,s,b,t],"invalid_level_order")
    def test_invalid_finite(self):
        a,m,s,b,t=fixture();b["result"]["XXBTZUSD"]["asks"][0][0]="NaN";self.reject([a,m,s,b,t],"invalid_decimal")
    def test_estimates_all_budgets(self):
        for a,p in [("XBTUSD","100000.0"),("ETHUSD","3000.00"),("SOLUSD","100.00")]:
            s=self.ok(a,p)
            for cash in ("20","50","100"):
                n=estimate_buy(s,cash=cash,max_budget=cash,when=s.received)
                x=estimate_buy(s,cash=cash,max_budget=cash,when=s.received,stress=2)
                self.assertEqual(n.quantity%LOT,0);self.assertLessEqual(-n.cash_change,D(cash))
                self.assertLessEqual(x.quantity,n.quantity)
                self.assertGreaterEqual(n.price_assumption,s.ask);self.assertGreaterEqual(x.price_assumption,n.price_assumption)
                self.assertFalse(n.real_orders);self.assertTrue(n.paper_only)
                for q,st in ((n,1),(x,2)):
                    sell=estimate_sell(s,held_quantity=q.quantity,when=s.received,stress=st)
                    self.assertLess(sell.cash_change,-q.cash_change)
                    self.assertLessEqual(sell.price_assumption,s.bid)
                    self.assertEqual(sell.gross%QUOTE,0)
    def test_no_raise_minimum(self):
        s=self.ok()
        with self.assertRaisesRegex(Unavailable,"below_minimum"):
            estimate_buy(s,cash="20",max_budget="5",when=s.received)
    def test_refuse_size_not_partial(self):
        a,m,z,b,t=fixture();b["result"]["XXBTZUSD"]["asks"][0][1]="0.00006"
        s=inspect_quote(a,m,z,b,t)
        with self.assertRaisesRegex(Unavailable,"insufficient_visible_size"):
            estimate_buy(s,cash="20",max_budget="20",when=s.received)
    def test_sell_lot_and_size(self):
        s=self.ok()
        for q,reason in [("0.00005999","below_minimum_or_precision"),("0.000060001","below_minimum_or_precision"),("1.00000001","insufficient_visible_size")]:
            with self.assertRaisesRegex(Unavailable,reason):
                estimate_sell(s,held_quantity=q,when=s.received)
    def test_stale_estimate(self):
        s=self.ok()
        with self.assertRaisesRegex(Unavailable,"stale_quote"):
            estimate_buy(s,cash="20",max_budget="20",when=s.received+timedelta(seconds=6))
    def test_unaligned_close(self):
        *a,t=fixture();self.reject(a+[replace(t,closed_at=t.closed_at+timedelta(seconds=1))],"unaligned_close")
    def test_stale_clock(self):
        *a,t=fixture();self.reject(a+[replace(t,clock_requested=t.clock_requested-timedelta(seconds=60),clock_received=t.clock_received-timedelta(seconds=60),server_unix=t.server_unix-60)],"invalid_clock_check")
    def test_cash_budget_cap_and_zero(self):
        s=self.ok()
        n=estimate_buy(s,cash="20",max_budget="100",when=s.received)
        self.assertLessEqual(-n.cash_change,D("20"))
        self.assertGreater((n.quantity+LOT)*n.price_assumption*(1+D(".008")),D("19.99998"))
        for cash,budget in [("0","20"),("20","0")]:
            with self.assertRaisesRegex(Unavailable,"below_minimum"):
                estimate_buy(s,cash=cash,max_budget=budget,when=s.received)
    def test_forged_book_invalid(self):
        s=self.ok()
        with self.assertRaisesRegex(Unavailable,"invalid_snapshot_book"):
            estimate_buy(replace(s,bid=s.ask),cash="20",max_budget="20",when=s.received)
    def test_stress_type(self):
        s=self.ok()
        with self.assertRaisesRegex(Unavailable,"invalid_cost_stress"):
            estimate_buy(s,cash="20",max_budget="20",when=s.received,stress=True)

if __name__=="__main__":
    unittest.main()
