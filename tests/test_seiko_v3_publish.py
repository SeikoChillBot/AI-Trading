import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from seiko_v3 import publish

ROOT=Path(__file__).resolve().parents[1]

class PublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        for path in ('project_alpha/data/bars.json','docs/alpha/status.json','reports/scientific_memory.json','state/strategy_knowledge_base.json','reports/strategy_forward.json','reports/ai_research_status.json','reports/ai_research_proposals.json','reports/realistic_metrics.json','reports/multi_asset_micro_metrics.json','state/strategy_forward_positions.json'):
            target=self.root/path
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/path,target)
        # Tiny sentinel archives, not actual market output; actual checked-in OHLC used for replay.
        for path in ('reports/realistic_history.csv','reports/multi_asset_micro_history.csv','docs/index.html'):
            (self.root/path).parent.mkdir(parents=True,exist_ok=True)
            (self.root/path).write_text('legacy sample\n'*100)
        subprocess.run(['git','init','-q',str(self.root)],check=True)
        subprocess.run(['git','-C',str(self.root),'add','.'],check=True)
        subprocess.run(['git','-C',str(self.root),'-c','user.name=Test','-c','user.email=test@example.com','commit','-qm','Fixture'],check=True)
        self.bars=json.loads((self.root/'project_alpha/data/bars.json').read_text())
        self.now=datetime.fromisoformat(self.bars['BTC'][-1][0]).replace(tzinfo=timezone.utc)+timedelta(days=1,hours=12)
    def tearDown(self): self.tmp.cleanup()
    def test_integration_archival_and_idempotence(self):
        before=(self.root/'reports/realistic_history.csv').read_bytes()
        archive=publish.freeze_archive(self.root)
        self.assertEqual(publish.freeze_archive(self.root),archive)
        self.assertGreater(len(archive['source_commit']),30)
        data=publish.collect_daily(self.root,now=self.now,get=lambda _:self.fail('fresh cache should not call network'))
        publish.refresh_gemini_context(self.root,data,now=self.now)
        first=publish.build(self.root,bars=data,now=self.now)
        report=json.loads(first.read_text())
        self.assertEqual(report['mode'],'paper_only');self.assertFalse(report['real_orders'])
        self.assertEqual(len(report['robots']),30)
        self.assertEqual(report['continuity']['count'],36)
        self.assertEqual(report['counts']['paper_validated'],0)
        self.assertTrue(all(not r['history'] for r in report['robots']))
        replay=json.loads((self.root/'docs/v3/replay.json').read_text())
        self.assertEqual(len(replay['replays']),30)
        for robot in report['robots']:
            h=robot['historical']['holdout']; row=replay['replays'][robot['id']]
            self.assertEqual(row['scope'],'historical_holdout_not_proof')
            self.assertEqual(row['end'],h['strategy']['end'])
            self.assertAlmostEqual(row['points'][-1]['net_pct'],h['strategy']['net_pct'],places=5)
        legacy=json.loads((self.root/'docs/v3/legacy-summary.json').read_text())
        self.assertEqual(sum(len(g['strategies']) for g in legacy['groups']),36)
        snapshot=(self.root/'docs/v3/legacy-summary.json').read_bytes()
        state=self.root/publish.STORE/'roster.json'; saved=state.read_bytes()
        continuity_before=(self.root/publish.STORE/'continuity.json').read_bytes()
        publish.build(self.root,bars=data,now=self.now)
        old_state=json.loads(saved); new_state=json.loads(state.read_bytes())
        self.assertEqual(new_state['robots'],old_state['robots'])
        self.assertEqual(new_state['generations'],old_state['generations'])
        self.assertEqual(new_state['research_queue'][:len(old_state['research_queue'])],old_state['research_queue'])
        self.assertEqual((self.root/publish.STORE/'continuity.json').read_bytes(),continuity_before)
        saved=state.read_bytes()
        self.assertEqual((self.root/'docs/v3/legacy-summary.json').read_bytes(),snapshot)
        old=(self.root/'docs/index.html').read_bytes()
        publish.install_entry(self.root);publish.install_entry(self.root)
        self.assertEqual((self.root/'docs/legacy.html').read_bytes(),old)
        self.assertIn(b'./v3/',(self.root/'docs/index.html').read_bytes())
        self.assertEqual((self.root/'reports/realistic_history.csv').read_bytes(),before)
        self.assertFalse(any('seiko_v3' in f['path'] for f in archive['files']))
        publish.mark_failure(self.root,ValueError('not published'))
        self.assertEqual(json.loads(first.read_text())['health']['state'],'data_unavailable')
        self.assertEqual(state.read_bytes(),saved)
    def test_reject_revised_or_stale_market(self):
        now=self.now+timedelta(days=1)
        with self.assertRaises(ValueError):
            publish.collect_daily(self.root,now=now,get=lambda _:self.bars)
        self.assertFalse((self.root/publish.STORE/'bars.json').exists())
        bad=json.loads(json.dumps(self.bars))
        for rows in bad.values(): rows.append([(now.date()-timedelta(days=1)).isoformat(),1,1])
        bad['BTC'][0][1]*=2
        with self.assertRaises(ValueError): publish.collect_daily(self.root,now=now,get=lambda _:bad)
        self.assertFalse((self.root/publish.STORE/'bars.json').exists())

if __name__=='__main__': unittest.main()
