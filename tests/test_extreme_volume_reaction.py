import unittest
from research_tools.extreme_volume_reaction import signals,run,STEP,N
class Test(unittest.TestCase):
 def bars(self):return [(i*STEP,100,100,1) for i in range(N+20)]
 def test_no_lookahead_and_cluster(self):
  b=self.bars();b[N]=(N*STEP,100,101,5);b[N+1]=((N+1)*STEP,100,99,5);self.assertEqual(signals(b),[(N,5,0.010000000000000009)])
 def test_delay_and_fees(self):
  b=self.bars();b[N]=(N*STEP,100,101,5);b[N+1]=((N+1)*STEP,200,200,1);b[N+2]=((N+2)*STEP,100,100,1);b[N+4]=((N+4)*STEP,110,110,1)
  r=run(b,signals(b),'momentum',2,.009);s=run(b,signals(b),'momentum',2,.018)
  self.assertEqual(r['n'],1);self.assertGreater(r['net_pct'],0);self.assertGreater(r['net_pct'],s['net_pct'])
 def test_gap(self):
  b=self.bars();b[N]=(N*STEP,100,101,5);del b[N+1];self.assertEqual(run(b,signals(b),'momentum',2,.009)['n'],0)
 def test_direction(self):
  b=self.bars();b[N]=(N*STEP,100,99,5);self.assertEqual(run(b,signals(b),'momentum',2,.009)['n'],0);self.assertEqual(run(b,signals(b),'contrarian',2,.009)['n'],1)
if __name__=='__main__':unittest.main()
