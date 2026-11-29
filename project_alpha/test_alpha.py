import unittest
from datetime import date,timedelta
from project_alpha import autopilot as a

def fixture(n=700):
    dates=[(date(2023,1,1)+timedelta(days=i)).isoformat() for i in range(n)]
    data={asset:[[100+i*.2,100+i*.2] for i in range(n)] for asset in a.ASSETS}
    return dates,data

class AlphaTest(unittest.TestCase):
    def test_cash(self):
        d,x=fixture()
        m=a.replay(d,x,{"family":"cash","assets":["BTC"],"lookback":30},200,400)
        self.assertEqual(m["net"],0); self.assertEqual(m["orders"],0)
    def test_costs_no_forced_exit(self):
        d,x=fixture(); s={"family":"hold","assets":["BTC"],"lookback":30}
        low=a.replay(d,x,s,200,400,.008); high=a.replay(d,x,s,200,400,.016)
        self.assertGreater(low["net"],high["net"]); self.assertEqual(low["closed"],0)
        self.assertEqual(low["orders"],1)
    def test_no_lookahead(self):
        d,x=fixture(); s={"family":"trend","assets":["BTC"],"lookback":30}
        before=a.replay(d,x,s,200,201); x["BTC"][200][1]=1
        after=a.replay(d,x,s,200,201)
        self.assertEqual(before["orders"],after["orders"]); self.assertEqual(before["cost"],after["cost"])
    def test_risk_and_passive(self):
        d,x=fixture()
        for i in range(201,len(d)): x["BTC"][i]=[10,10]
        for family,stopped,orders in (("hold",False,1),("trend",True,2)):
            m=a.replay(d,x,{"family":family,"assets":["BTC"],"lookback":30},200,400)
            self.assertEqual(m["stopped"],stopped); self.assertEqual(m["orders"],orders)
    def test_missing_bar(self):
        d,x=fixture(); rows=[[day,*v] for day,v in zip(d,x["BTC"])]
        del rows[400]
        with self.assertRaises(ValueError): a.validate(rows)
    def test_frozen_window(self):
        d,x=fixture(); r={"screen":{"candidate":{"family":"trend","assets":["BTC"],"lookback":30}},"start":d[-20]}
        m=a.assess(d,x,r,1)
        self.assertEqual(m["observations"],20); self.assertNotEqual(m["status"],"paper_qualified")
        r["start"]=d[500]; self.assertEqual(a.assess(d,x,r,1)["observations"],90)
    def test_grid(self):
        g=a.grid(0,{"ideas":[]})
        self.assertEqual(len(g),39); self.assertEqual(len(set(map(a.digest,g))),39)
    def test_screen(self):
        d,x=fixture(); r=a.screen(d,x,0,{"ideas":[]})
        self.assertEqual(r["tested"],39)
        self.assertIn(r["reason"],("no_positive_stress_in_every_fold","historical_gate_rejected","frozen_for_future_only"))

if __name__=="__main__": unittest.main()
