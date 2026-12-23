from decimal import Decimal as D
import unittest
from research_tools.intraday_btc_pilot import run,qty_for,periods

def bars(values,opens=None):
 return [(i*1800,D(str(opens[i] if opens else c)),D(str(c))) for i,c in enumerate(values)]
class PaperPilotTests(unittest.TestCase):
 def test_flat_cash(self):
  x=bars([100000]*150)
  r=run(x,0,len(x)*1800,D(100),D('.009'),1)
  self.assertEqual((r['orders'],r['net_pct'],r['closed']),(0,0,0))
  self.assertAlmostEqual(r['hold_pct'],-0.892,places=3)
 def test_next_open_not_signal_close(self):
  values=[100000]*48+[105000,102000,100000,100000]+[100000]*20
  opens=values[:];opens[49]=110000;opens[51]=99000
  r=run(bars(values,opens),0,len(values)*1800,D(100),D('.009'),1)
  q=qty_for(D(35),D(110000),D('.009'))
  expected=float((D(100)-q*D(110000)*D('1.009')+q*D(99000)*D('.991')-D(100)))
  self.assertEqual(r['closed'],1);self.assertAlmostEqual(r['net_pct'],expected,places=7)
 def test_missing_next_open_cancels_pending(self):
  values=[100000]*48+[105000]+[100000]*20
  x=[p for p in bars(values) if p[0]!=49*1800]
  r=run(x,0,len(values)*1800,D(100),D('.009'),1)
  self.assertEqual((r['orders'],r['skip_gap_pending']),(0,1))
 def test_minimum_blocks_small_order(self):
  values=[200000]*48+[210000]+[210000]*8
  r=run(bars(values),0,len(values)*1800,D(20),D('.009'),1)
  self.assertGreater(r['blocked'],0);self.assertEqual(r['orders'],0)
 def test_guard_closes_and_no_reentry(self):
  values=[100000]*48+[105000,105000,50000,50000]+[90000]*100
  r=run(bars(values),0,len(values)*1800,D(100),D('.009'),1)
  self.assertTrue(r['stopped']);self.assertEqual(r['closed'],1);self.assertEqual(r['orders'],2);self.assertFalse(r['open_position']);self.assertGreaterEqual(r['max_dd_pct'],10)
 def test_fee_double_worse_same_fills(self):
  values=[100000]*48+[105000,104000,100000,100000]+[100000]*20
  a=run(bars(values),0,72*1800,D(100),D('.009'),1);b=run(bars(values),0,72*1800,D(100),D('.018'),1)
  self.assertEqual(a['orders'],b['orders']);self.assertGreater(a['net_pct'],b['net_pct'])
if __name__=='__main__':unittest.main()
