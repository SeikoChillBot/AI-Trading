import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from seiko_equities.data import ASSETS, _fetch, normalize, sessions
from seiko_equities.engine import _buy_budget, _fee, advance, roster, vacant
from seiko_equities.publish import PUBLIC, STATE, advance_state, execute


def fixture():
    first = datetime(2024, 1, 1, tzinfo=timezone.utc)
    days = [(first + timedelta(days=i)).date().isoformat() for i in range(504)]
    bars = {asset: {d: (100 + i / 2, 100.1 + i / 2) for i, d in enumerate(days)} for asset in ASSETS}
    return days, bars


def clock(day):
    return datetime.fromisoformat(day).replace(hour=23, tzinfo=timezone.utc)


class EquitiesTest(unittest.TestCase):
    def test_calendar_holiday_early_close_and_weekend(self):
        day = "2026-11-27"  # Fri after US Thanksgiving, 13:00 ET close
        before = datetime(2026, 11, 27, 18, 29, tzinfo=timezone.utc)
        self.assertEqual(sessions(before)[-1], "2026-11-25")
        self.assertEqual(sessions(before + timedelta(minutes=1))[-1], day)
        self.assertEqual(sessions(before + timedelta(days=2))[-1], day)

    def test_adjusted_prices_require_valid_usd_adjclose(self):
        day = "2026-12-11"
        timestamp = int(clock(day).replace(hour=15).timestamp())
        meta = {"symbol": "SPY", "currency": "USD", "exchangeTimezoneName": "America/New_York",
                "instrumentType": "ETF"}
        item = {"meta": meta, "timestamp": [timestamp], "indicators": {
            "quote": [{"open": [100], "close": [110]}], "adjclose": [{"adjclose": [55]}]}}
        data = {"chart": {"result": [item], "error": None}}
        self.assertEqual(normalize("SPY", data, [day]), {day: (50.0, 55)})
        item["indicators"]["adjclose"][0]["adjclose"][0] = None
        with self.assertRaises(ValueError):
            normalize("SPY", data, [day])

    def test_access_denial_does_not_try_another_host(self):
        exc = HTTPError("https://unused.invalid", 429, "rate limited", {}, None)
        with patch("seiko_equities.data.urlopen", side_effect=exc) as req:
            with self.assertRaises(PermissionError):
                _fetch("SPY", ["2026-12-11"])
        self.assertEqual(req.call_count, 1)

    def test_buy_spread_floor_and_stress_never_exceed_cash(self):
        for budget in (21.0, 25.0, 280.0, 1000.0):
            for multiplier in (1, 2):
                size = _buy_budget(budget, multiplier)
                self.assertLessEqual(size + _fee(size, multiplier), budget + 1e-8)
        self.assertEqual(_fee(20.0, 2), 2.0)

    def test_signal_uses_prior_closes_and_total_return_rebase_invariant(self):
        spec = roster()[0]
        points = [(100 + i, 101 + i) for i in range(60)]
        day = len(points) - 1
        closes = [p[1] for p in points[:-1]]
        a = advance(vacant(), spec, points, day, closes)
        b = advance(vacant(), spec, [(x*.5, y*.5) for x, y in points], day, [x*.5 for x in closes])
        self.assertEqual(a, b)
        self.assertEqual(a["strategy"]["orders"], 1)
        shocked = points[:-1]+[(points[-1][0], points[-1][1]*.8)]
        c = advance(vacant(), spec, shocked, day, closes)
        self.assertEqual(c["strategy"]["orders"], a["strategy"]["orders"])
        self.assertEqual(c["strategy"]["basis"], a["strategy"]["basis"])
        self.assertNotEqual(c["strategy"]["net"], a["strategy"]["net"])

    def test_same_day_is_idempotent_no_retroactive_trades_and_gaps_pause(self):
        days, bars = fixture()
        historical = days[:-4]
        state = advance_state(None, historical, bars, clock(historical[-1]))
        self.assertEqual(len(state["robots"]), 6)
        self.assertTrue(all(not r["history"] for r in state["robots"]))
        self.assertEqual(advance_state(state, historical, bars, clock(historical[-1])), state)
        d1 = days[:-3]
        forward = advance_state(state, d1, bars, clock(d1[-1]))
        self.assertTrue(all(len(r["history"]) == 1 for r in forward["robots"]))
        paused = advance_state(forward, days[:-1], bars, clock(days[-2]))
        self.assertEqual(paused["gaps"], [days[-3]])
        for r, old in zip(paused["robots"], forward["robots"]):
            self.assertEqual(r["status"], "coverage_paused")
            self.assertEqual(r["history"], old["history"])
            self.assertEqual(r["spec"], old["spec"])

    def test_entry_point_data_failure_preserves_state_and_explicitly_reports_stale(self):
        days, bars = fixture()
        with TemporaryDirectory() as path:
            root = Path(path)
            previous = days[:-1]
            self.assertTrue(execute(root, clock(previous[-1]), get=lambda n:(previous, bars),
                                    get_sessions=lambda n:previous))
            snapshot = (root / STATE).read_bytes()
            def refused(_):
                raise ValueError("missing final bar")
            self.assertFalse(execute(root, clock(days[-1]), get=refused,
                                     get_sessions=lambda n:days))
            self.assertEqual((root / STATE).read_bytes(), snapshot)
            published = json.loads((root / PUBLIC).read_text())
            self.assertFalse(published["real_orders"])
            self.assertEqual(published["last_session"], previous[-1])
            self.assertEqual(published["status"], "data_unavailable")
