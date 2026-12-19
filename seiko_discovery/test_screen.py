import unittest
from dataclasses import replace
from seiko_discovery.screen import Pool, screen, rank

class ScreeningTests(unittest.TestCase):
    def setUp(self):
        self.pool = Pool("example", 100000, 50000, 2, True, True, 30)
    def test_candidate(self):
        self.assertEqual(screen(self.pool)["status"], "research_only")
    def test_unknown_risk(self):
        self.assertIsNone(screen(replace(self.pool, risk_verified=False)))
    def test_no_sell_quote(self):
        self.assertIsNone(screen(replace(self.pool, sell_quote_verified=False)))
    def test_stale(self):
        self.assertIsNone(screen(replace(self.pool, age_seconds=121)))
    def test_low_liquidity(self):
        self.assertIsNone(screen(replace(self.pool, liquidity_usd=1)))
    def test_nonfinite(self):
        self.assertIsNone(screen(replace(self.pool, volume_24h_usd=float("nan"))))
    def test_deduplicate(self):
        self.assertEqual(len(rank([self.pool, self.pool])), 1)
