import unittest
from seiko_v3.evidence import rank

class EvidenceTests(unittest.TestCase):
    def trial(self, **kw):
        return dict(id="a",asset="ETHUSD",logic="mean_reversion",net_pct=3,
                    hold_net_pct=7,max_drawdown_pct=2,closed_trades=2,**kw)
    def test_positive_but_underperforming(self):
        row=rank([self.trial()])[0]
        self.assertLess(row["score"],0)
        self.assertFalse(row["validated"])
    def test_inactive_excluded(self):
        row=self.trial()
        row["closed_trades"]=0
        self.assertEqual(rank([row]),[])
    def test_invalid_excluded(self):
        row=self.trial()
        row["net_pct"]=float("nan")
        self.assertEqual(rank([row]),[])
    def test_rank(self):
        a=self.trial()
        b=dict(a,id="b",net_pct=12,closed_trades=20)
        self.assertEqual(rank([a,b])[0]["id"],"b")

if __name__=="__main__":
    unittest.main()
