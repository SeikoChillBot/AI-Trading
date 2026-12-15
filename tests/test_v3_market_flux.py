import unittest
from unittest.mock import patch
from pathlib import Path
from seiko_v3 import market_flux as m

START = 1_800_000
def bar(t, value):
    return [t, 1, 1, 1, 1, 1, value, 1]

def trade(t, id, price="100000", volume="1"):
    return [price, volume, t, "b", "m", "", id]

class FluxTests(unittest.TestCase):
    def test_closed_bar_and_baseline(self):
        rows = [bar(START+i*1800, 100+i%7) for i in range(-50, 0)]
        result = m.volume(rows + [bar(START, 300), bar(START+1800, 1e99)], START)
        self.assertEqual(result["baseline_bars"], 50)
        self.assertEqual(result["dollar_volume"], 300)
        self.assertTrue(result["unusual"])
        self.assertEqual(m.volume(rows + [bar(START, 1e99)], START)["status"], "unavailable")

    def test_duplicate_bar_and_nan(self):
        with self.assertRaises(ValueError):
            m.volume([bar(START, 20), bar(START, 30), bar(START+1800, 40)], START)
        with self.assertRaises(ValueError):
            m.volume([bar(START, float("nan")), bar(START+1800, 40)], START)

    @patch.object(m, "PAGE", 3)
    def test_cursor_overlap_and_half_open_interval(self):
        batches = iter([
            ([trade(START, 1), trade(START+3, 2), trade(START+4, 3)], (START+4)*10**9),
            ([trade(START+4, 3), trade(START+5, 4), trade(START+1800, 5)], (START+1800)*10**9),
        ])
        cursors = []
        def fetch(method, **params):
            self.assertEqual(method, "Trades")
            cursors.append(params["since"])
            return next(batches)
        result = m.prints(fetch, "XBTUSD", START, START+1800)
        self.assertEqual(cursors, [str(START*10**9), str((START+4)*10**9)])
        self.assertEqual(result["observed_trades"], 4)
        self.assertEqual(result["large_prints_100k_usd"], 4)
        self.assertEqual(result["status"], "observed")

    @patch.object(m, "PAGE", 1)
    def test_cap_stalled_or_error_is_not_complete(self):
        row = trade(START+1, 1)
        self.assertEqual(m.prints(lambda *a, **k: ([row], START*10**9+4), "X", START, START+1800, cap=1)["reason"], "page_cap")
        self.assertEqual(m.prints(lambda *a, **k: ([row], START*10**9), "X", START, START+1800)["reason"], "cursor_stalled")
        def broken(*a, **kw): raise OSError()
        bad = m.prints(broken, "X", START, START+1800)
        self.assertEqual(bad["status"], "unavailable")
        self.assertIsNone(bad["observed_trades"])

    @patch.object(m, "PAGE", 2)
    def test_error_after_first_page_preserves_observed_minimum(self):
        def fetch(*a, **k):
            if k["since"] != str(START*10**9): raise OSError()
            return [trade(START, 1), trade(START+1, 2)], (START+1)*10**9
        result = m.prints(fetch, "X", START, START+1800)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["observed_trades"], 2)

    @patch.object(m, "PAGE", 1)
    def test_busy_window_extends_beyond_legacy_eight_pages(self):
        requests = []
        def fetch(method, **params):
            requests.append(params["since"])
            n = len(requests)
            t = START + n * 100 if n < 12 else START + 1800
            return [trade(t, n)], t * 10**9
        result = m.prints(fetch, "X", START, START+1800, clock=lambda: 0)
        self.assertEqual(len(requests), 12)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["observed_trades"], 11)
        self.assertEqual(result["large_prints_100k_usd"], 11)

    @patch.object(m, "PAGE", 1)
    def test_hot_window_still_stops_at_hard_page_cap(self):
        requests = []
        def fetch(method, **params):
            requests.append(params["since"])
            n = len(requests)
            t = START + n
            return [trade(t, n)], t * 10**9
        result = m.prints(fetch, "X", START, START+1800, clock=lambda: 0)
        self.assertEqual(len(requests), 16)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["reason"], "page_cap")
        self.assertEqual(result["large_prints_100k_usd"], 16)
        self.assertEqual(result["coverage_to"], m.utc(START+16))

    @patch.object(m, "PAGE", 1)
    def test_deadline_preserves_partial_counts_and_coverage(self):
        elapsed = [0]
        requests = []
        def fetch(method, **params):
            requests.append(params["since"])
            n = len(requests)
            elapsed[0] += 15
            t = START + n * 10
            return [trade(t, n)], t * 10**9
        result = m.prints(fetch, "X", START, START+1800, clock=lambda: elapsed[0])
        self.assertEqual(len(requests), 4)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["reason"], "time_budget")
        self.assertEqual(result["observed_trades"], 4)
        self.assertEqual(result["coverage_to"], m.utc(START+40))
        # A later asset gets a fresh deadline, not the previous asset's remainder.
        result = m.prints(fetch, "Y", START, START+1800, clock=lambda: elapsed[0])
        self.assertEqual(len(requests), 8)
        self.assertEqual(result["observed_trades"], 4)

    @patch.object(m, "PAGE", 2)
    def test_normal_window_does_not_request_extra_pages(self):
        requests = []
        def fetch(method, **params):
            requests.append(params["since"])
            return [trade(START+1800, 1)], (START+1800)*10**9
        result = m.prints(fetch, "X", START, START+1800, clock=lambda: 0)
        self.assertEqual(len(requests), 1)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["observed_trades"], 0)

    @patch.object(m, "atomic_json")
    @patch.object(Path, "exists", return_value=True)
    def test_retry_does_not_change_archive(self, _exists, output):
        self.assertFalse(m.run(Path("/workspace"), START+1800))
        output.assert_not_called()

    @patch.object(m, "atomic_json")
    @patch.object(Path, "exists", return_value=False)
    def test_cli_batch_pipeline(self, _exists, out):
        def fetch(kind, **kwargs):
            if kind == "OHLC": return [bar(START, 2_500), bar(START+1800, 500)], START
            return [trade(START+2000, 11)], (START+2000)*10**9
        self.assertTrue(m.run(Path("/workspace"), START+1900, fetch, finished=lambda: START+1901))
        first, second = out.call_args_list
        self.assertTrue(str(first.args[0]).endswith("/state/v3_flux/1800000.json"))
        self.assertTrue(str(second.args[0]).endswith("/docs/v3/flux-data.json"))
        self.assertEqual(first.args[1], second.args[1])
        self.assertEqual(first.args[1]["observed_at"], m.utc(START+1901))
        self.assertEqual(first.args[1]["assets"]["BTC"]["prints"]["large_prints_100k_usd"], 0)
