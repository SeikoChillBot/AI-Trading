import datetime as dt
import json
from copy import deepcopy
from pathlib import Path
import unittest
from seiko_v3.continuity import cycle, public_report

ROOT=Path(__file__).resolve().parents[1]
class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.archive=json.loads((ROOT/'state/seiko_v3/legacy_archive.json').read_text())
        self.original=(ROOT/'state/strategy_forward_positions.json').read_bytes()
        self.state=json.loads(self.original)
        self.bars=json.loads((ROOT/'state/seiko_v3/bars.json').read_text())
        # Seed explicitly from the original frozen last observation, never from a later candle.
        last=dt.datetime.fromtimestamp(next(iter(self.state['tracks'].values()))['last_t'],dt.timezone.utc).date().isoformat()
        self.bars={a:[r for r in rows if r[0]<=last] for a,rows in self.bars.items()}
        self.now=dt.datetime.fromisoformat(last).replace(tzinfo=dt.timezone.utc)+dt.timedelta(days=1,hours=12)
    def test_exact_checkpoint_and_idempotence(self):
        s=cycle(ROOT,self.archive,self.bars,now=self.now)
        self.assertEqual(s['tracks'],self.state['tracks'])
        self.assertEqual(s['archived'],self.state['archived'])
        self.assertEqual(len(public_report(s)['tracks']),36)
        self.assertEqual(cycle(ROOT,self.archive,self.bars,s,now=self.now+dt.timedelta(hours=1)),s)
        self.assertEqual((ROOT/'state/strategy_forward_positions.json').read_bytes(),self.original)
    def test_increment_only_new_closed_day_and_keep_id(self):
        s=cycle(ROOT,self.archive,self.bars,now=self.now)
        bars=deepcopy(self.bars)
        for rows in bars.values():
            c=rows[-1][-1]
            rows.append([self.now.date().isoformat(),c,c*1.01])
        updated=cycle(ROOT,self.archive,bars,s,now=self.now+dt.timedelta(days=1))
        for k,r in s['tracks'].items():
            self.assertEqual(updated['tracks'][k]['observed_days'],r['observed_days']+1)
            self.assertEqual(updated['tracks'][k]['started_at'],r['started_at'])
            self.assertEqual(updated['tracks'][k]['spec'],r['spec'])
            self.assertEqual(updated['history'][k][0],s['history'][k][0])
            self.assertEqual(len(updated['history'][k]),2)
        self.assertEqual((ROOT/'state/strategy_forward_positions.json').read_bytes(),self.original)
    def test_skipped_session_pauses_not_backfills(self):
        s=cycle(ROOT,self.archive,self.bars,now=self.now)
        bars=deepcopy(self.bars)
        for rows in bars.values():
            c=rows[-1][-1]
            for i in range(2): rows.append([(self.now.date()+dt.timedelta(days=i)).isoformat(),c,c*1.01])
        pause=cycle(ROOT,self.archive,bars,s,now=self.now+dt.timedelta(days=2))
        self.assertTrue(all(r['status']=='paused_missing_forward_observation' for r in pause['tracks'].values()))
        self.assertEqual(pause['history'],s['history'])
        self.assertEqual([r['observed_days'] for r in pause['tracks'].values()],[r['observed_days'] for r in s['tracks'].values()])
    def test_source_mismatch_fails_closed(self):
        a=deepcopy(self.archive);next(x for x in a['files'] if x['path']=='state/strategy_forward_positions.json')['git_blob']='0'*40
        with self.assertRaises(ValueError):cycle(ROOT,a,self.bars,now=self.now)

if __name__=='__main__':unittest.main()
