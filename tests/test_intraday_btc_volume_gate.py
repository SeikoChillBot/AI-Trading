import unittest
from decimal import Decimal as D
from collections import deque
from research_tools.intraday_btc_volume_gate import feature,run,LOOKBACK,STEP
class Tests(unittest.TestCase):
 def test_gate_excludes_current(self):
  h=deque([(D(100),D(10))]*LOOKBACK,maxlen=LOOKBACK)
  self.assertEqual(feature(h,D(20),D(104)),(D('.04'),True))
  self.assertEqual(feature(h,D('19.99'),D(104)),(D('.04'),False))
  self.assertIsNone(feature(list(h)[:-1],D(20),D(104)))
 def test_no_zero_denominator(self):
  h=[(D(100),D(0))]*LOOKBACK
  self.assertFalse(feature(h,D(1),D(104))[1])
 def sample(self,high_volume):
  return [(i*STEP,D(100) if i<=LOOKBACK else D(104),D(104) if i==LOOKBACK else D(100),D(20) if i==LOOKBACK and high_volume else D(10)) for i in range(LOOKBACK+50)]
 def test_only_gate_changes_entry(self):
  b=self.sample(False); end=b[-1][0]+STEP
  a=run(b,end,[],D(100),D('.009'),False); c=run(b,end,[],D(100),D('.009'),True)
  self.assertGreater(a['orders'],0);self.assertEqual(c['orders'],0);self.assertEqual(a['start'],c['start'])
 def test_passes_identical(self):
  b=self.sample(True);end=b[-1][0]+STEP
  a=run(b,end,[],D(100),D('.009'),False);c=run(b,end,[],D(100),D('.009'),True)
  for k in ('orders','fees','net_pct','closed','start'): self.assertEqual(a[k],c[k])
 def test_no_execution_same_bar(self):
  b=self.sample(True)[:LOOKBACK+1];end=b[-1][0]+STEP
  r=run(b,end,[],D(100),D('.009'),True)
  self.assertEqual(r['orders'],0)
 def test_gap_cancels_pending(self):
  b=self.sample(True);del b[LOOKBACK+1];end=b[-1][0]+STEP
  a=run(b,end,[(LOOKBACK+1)*STEP],D(100),D('.009'),True)
  self.assertEqual(a['orders'],0);self.assertEqual(a['cancelled_on_gap'],1)
 def test_stress_costs(self):
  b=self.sample(True);end=b[-1][0]+STEP
  a=run(b,end,[],D(100),D('.009'),True);c=run(b,end,[],D(100),D('.018'),True)
  self.assertLess(c['net_pct'],a['net_pct'])
if __name__=='__main__':unittest.main()
